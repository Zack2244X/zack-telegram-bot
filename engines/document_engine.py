"""
Document Engine: PDF / TXT / Image processing with OCR and smart page search.

Supports:
  - PDF text extraction (native + OCR fallback for scanned pages)
  - Image OCR (handwritten / printed) via Tesseract
  - TXT file reading
  - Semantic page search via AI
  - Page extraction as original format (PDF page → PDF, image → image)
"""

import os
import io
import re
import asyncio
import logging
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
import pytesseract
from PIL import Image, ImageFilter, ImageEnhance, ImageOps

# Arabic NLP libraries
import pyarabic.araby as araby
from tashaphyne.stemming import ArabicLightStemmer
try:
    from qalsadi.analex import Analex
    _QALSADI_ANALYZER = Analex()
    _HAS_QALSADI = True
except Exception:
    _QALSADI_ANALYZER = None
    _HAS_QALSADI = False

from config.settings import DOWNLOAD_DIR

logger = logging.getLogger(__name__)

# Global Tashaphyne stemmer instance
_TASHAPHYNE_STEMMER = ArabicLightStemmer()

# ──────────────────────────────────────────────
# In-memory store: user_id → list of documents
# Each doc = {
#   "doc_id": str,
#   "file_type": "pdf" | "txt" | "image",
#   "file_path": str,        # original file on disk
#   "file_name": str,        # original filename
#   "pages": [               # list of page dicts
#       {"page_num": int, "text": str, "is_image": bool}
#   ]
# }
# ──────────────────────────────────────────────
USER_DOCUMENTS: dict[int, list[dict]] = {}

DOC_DIR = DOWNLOAD_DIR / "documents"
DOC_DIR.mkdir(exist_ok=True)


# ================================================================
#  ARABIC TEXT NORMALIZER (core of Arabic support)
# ================================================================

# Map of Arabic character variations → canonical form
_ARABIC_NORM_MAP = str.maketrans({
    # Alef variants → bare Alef
    'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا',
    # Taa Marbuta → Haa (ة → ه)
    'ة': 'ه',
    # Alef Maqsura → Yaa (ى → ي)
    'ى': 'ي',
    # Waw with hamza
    'ؤ': 'و',
    # Yaa with hamza
    'ئ': 'ي',
})

# Arabic diacritics (tashkeel) regex
_DIACRITICS_RE = re.compile(r'[\u064B-\u065F\u0670\u06D6-\u06ED]')

# Tatweel (kashida) ـ
_TATWEEL_RE = re.compile(r'\u0640')

# Egyptian dialect synonyms: maps common variations to a canonical form
# This helps match "فصل" when user searches "باب" etc.
# NOW includes plural forms for better coverage
_EGYPTIAN_SYNONYMS = {
    'فصل': ['باب', 'جزء', 'قسم', 'محور', 'وحده', 'وحدة', 'فصول', 'ابواب', 'اجزاء', 'اقسام'],
    'صفحه': ['ورقه', 'ورقة', 'صفحة', 'بيدج', 'صفحات', 'ورقات'],
    'مقدمه': ['تمهيد', 'مدخل', 'افتتاحيه'],
    'خاتمه': ['نهايه', 'خلاصه', 'ملخص'],
    'تمرين': ['تدريب', 'سؤال', 'مسأله', 'مساله', 'تمارين', 'تدريبات', 'اسئله', 'مسايل'],
    'جدول': ['قائمه', 'قايمه', 'ليسته', 'جداول', 'قوايم'],
    'رسم': ['شكل', 'صوره', 'صورة', 'توضيح', 'رسمه', 'رسومات', 'اشكال', 'صور'],
    'تعريف': ['معني', 'معنى', 'مفهوم', 'ايه هو', 'ايه هي', 'يعني ايه', 'تعريفات'],
    'مثال': ['زي', 'نموذج', 'امثله', 'نماذج'],
    'نتيجه': ['حل', 'اجابه', 'اجابة', 'ناتج', 'نتايج', 'حلول', 'اجابات'],
    'مراجع': ['مصادر', 'مرجع', 'ريفرنس', 'references'],
    'فهرس': ['محتويات', 'اندكس', 'index'],
    'موصل': ['موصلات', 'توصيل', 'موصله'],
    'مقاومه': ['مقاومات', 'مقاوم'],
    'كهرباء': ['كهربايي', 'كهرباييه', 'كهربيه', 'كهربي', 'الكهربا'],
    'تيار': ['تيارات'],
    'جهد': ['فولت', 'فرق جهد', 'جهود'],
    'دائره': ['دوائر', 'داره', 'دواير'],
    'قانون': ['قوانين', 'نظريه', 'نظريات'],
    'معادله': ['معادلات', 'معادله رياضيه'],
}


def normalize_arabic(text: str) -> str:
    """
    Full Arabic text normalization pipeline using PyArabic + custom rules:
      1. Remove diacritics (tashkeel) via PyArabic
      2. Remove tatweel (kashida)
      3. Normalize letter variants (أإآ→ا, ة→ه, ى→ي, etc.)
      4. Collapse whitespace
    """
    if not text:
        return ""
    # PyArabic professional diacritics removal
    text = araby.strip_tashkeel(text)
    text = araby.strip_tatweel(text)
    # Normalize hamza variants via PyArabic
    text = araby.normalize_hamza(text)
    # Custom normalization for Egyptian dialect compat (ة→ه, ى→ي)
    text = text.translate(_ARABIC_NORM_MAP)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def expand_query_with_synonyms(query_words: list[str]) -> list[str]:
    """
    Expand search query words with Egyptian dialect synonyms.
    Input words should already be normalized.
    """
    expanded = set(query_words)
    for word in query_words:
        # Check if word is a key
        if word in _EGYPTIAN_SYNONYMS:
            expanded.update(normalize_arabic(s) for s in _EGYPTIAN_SYNONYMS[word])
        # Check if word is a synonym value
        for canonical, synonyms in _EGYPTIAN_SYNONYMS.items():
            norm_synonyms = [normalize_arabic(s) for s in synonyms]
            if word in norm_synonyms or word == normalize_arabic(canonical):
                expanded.add(normalize_arabic(canonical))
                expanded.update(norm_synonyms)
    return list(expanded)


# ================================================================
#  ARABIC STEMMER & ROOT EXTRACTION (Tashaphyne + Qalsadi)
# ================================================================

def arabic_light_stem(word: str) -> str:
    """
    Arabic stemmer using Tashaphyne library (professional Arabic stemmer).
    Returns the stem of the word.
    Falls back to basic prefix/suffix stripping if Tashaphyne fails.
    """
    if not word or len(word) <= 2:
        return word
    try:
        _TASHAPHYNE_STEMMER.light_stem(word)
        stem = _TASHAPHYNE_STEMMER.get_stem()
        if stem and len(stem) >= 2:
            return stem
    except Exception:
        pass
    # Fallback: basic stripping
    w = word
    for prefix in ('وبال', 'فبال', 'كال', 'بال', 'وال', 'فال', 'لل', 'ال', 'و', 'ف', 'ب', 'ك', 'ل'):
        if w.startswith(prefix) and len(w) - len(prefix) >= 3:
            w = w[len(prefix):]
            break
    for suffix in ('ات', 'ون', 'ين', 'ان', 'هم', 'كم', 'نا', 'ها', 'ي', 'ه'):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            w = w[:-len(suffix)]
            break
    return w


def arabic_root(word: str) -> str:
    """
    Extract Arabic root using Tashaphyne, with Qalsadi fallback.
    Root is the 3-letter base (e.g., المقاومة → قوم, الكهربائية → كهرب).
    """
    if not word or len(word) <= 2:
        return word
    # Try Tashaphyne root
    try:
        _TASHAPHYNE_STEMMER.light_stem(word)
        root = _TASHAPHYNE_STEMMER.get_root()
        if root and len(root) >= 2 and root != word:
            return root
    except Exception:
        pass
    # Try Qalsadi morphological analyzer (has full Arabic dictionary)
    if _HAS_QALSADI:
        try:
            results = _QALSADI_ANALYZER.check_word(word)
            if results:
                root = results[0].get('root', '')
                if root and len(root) >= 2:
                    return root
        except Exception:
            pass
    return arabic_light_stem(word)


def get_stem_variants(word: str) -> set[str]:
    """
    Get comprehensive variants of a word for matching:
    - Original word
    - Tashaphyne stem
    - Tashaphyne/Qalsadi root
    - Without ال prefix
    """
    variants = {word}
    stem = arabic_light_stem(word)
    variants.add(stem)
    root = arabic_root(word)
    variants.add(root)
    # Also add the word without 'ال' prefix
    if word.startswith('ال') and len(word) > 3:
        no_al = word[2:]
        variants.add(no_al)
        variants.add(arabic_light_stem(no_al))
    # Discard empty or too-short entries
    return {v for v in variants if v and len(v) >= 2}


# ================================================================
#  IMAGE PREPROCESSING (for better Arabic OCR)
# ================================================================

def _preprocess_for_ocr(image: Image.Image) -> Image.Image:
    """
    Preprocess image for better Arabic/handwriting OCR:
      1. Convert to grayscale
      2. Upscale small images (Arabic needs higher res)
      3. Enhance contrast
      4. Sharpen
      5. Adaptive binarization
    """
    # Grayscale
    img = image.convert('L')

    # Upscale small images (Arabic OCR needs at least 300 DPI equivalent)
    w, h = img.size
    if w < 1500 or h < 1500:
        scale = max(1500 / w, 1500 / h, 1.0)
        if scale > 1.0:
            img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    # Enhance contrast
    enhancer = ImageEnhance.Contrast(img)
    img = enhancer.enhance(1.8)

    # Sharpen
    img = img.filter(ImageFilter.SHARPEN)

    # Auto-invert if background is dark
    img = ImageOps.autocontrast(img, cutoff=2)

    return img


# ================================================================
#  TEXT EXTRACTION
# ================================================================

def _ocr_image(image: Image.Image) -> str:
    """
    Run Tesseract OCR on a PIL Image with Arabic optimization.
    Tries multiple strategies for best result.
    """
    best_text = ""

    # Strategy 1: Preprocessed + Arabic-first with PSM 6 (uniform block)
    try:
        processed = _preprocess_for_ocr(image)
        config_main = '--psm 6 --oem 3'
        text = pytesseract.image_to_string(
            processed, lang="ara+eng", config=config_main
        ).strip()
        if len(text) > len(best_text):
            best_text = text
    except Exception as e:
        logger.warning(f"OCR Strategy 1 failed: {e}")

    # Strategy 2: Raw image + PSM 3 (auto page segmentation) for native docs
    if len(best_text) < 20:
        try:
            text = pytesseract.image_to_string(
                image, lang="ara+eng", config='--psm 3 --oem 3'
            ).strip()
            if len(text) > len(best_text):
                best_text = text
        except Exception as e:
            logger.warning(f"OCR Strategy 2 failed: {e}")

    # Strategy 3: For handwriting — PSM 4 (single column) + preprocessed
    if len(best_text) < 20:
        try:
            processed = _preprocess_for_ocr(image)
            text = pytesseract.image_to_string(
                processed, lang="ara", config='--psm 4 --oem 3'
            ).strip()
            if len(text) > len(best_text):
                best_text = text
        except Exception as e:
            logger.warning(f"OCR Strategy 3 failed: {e}")

    # Post-process: clean up common OCR noise
    best_text = _clean_ocr_text(best_text)
    return best_text


def _clean_ocr_text(text: str) -> str:
    """Clean up common OCR artifacts from Arabic text."""
    if not text:
        return ""
    # Remove isolated single non-Arabic characters (OCR noise)
    text = re.sub(r'(?<![a-zA-Z])[a-zA-Z](?![a-zA-Z])', '', text)
    # Remove excessive punctuation noise
    text = re.sub(r'[.]{3,}', '...', text)
    text = re.sub(r'[-_=]{3,}', '', text)
    # Collapse blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def extract_pdf_pages(pdf_path: str) -> list[dict]:
    """
    Extract text from every page of a PDF.
    Uses native text first; falls back to OCR for scanned/image pages.
    Returns list of {"page_num": 1, "text": "...", "text_normalized": "...", "is_image": False}
    """
    pages = []
    try:
        doc = fitz.open(pdf_path)
        for i, page in enumerate(doc):
            text = page.get_text("text").strip()

            # If native text is very short, try OCR on rendered image
            is_image = False
            if len(text) < 30:
                pix = page.get_pixmap(dpi=300)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                ocr_text = _ocr_image(img)
                if len(ocr_text) > len(text):
                    text = ocr_text
                    is_image = True

            pages.append({
                "page_num": i + 1,
                "text": text,
                "text_normalized": normalize_arabic(text.lower()),
                "is_image": is_image,
            })
        doc.close()
    except Exception as e:
        logger.error(f"PDF Extraction Error: {e}")
    return pages


def extract_image_text(image_path: str) -> str:
    """OCR a standalone image file with preprocessing."""
    try:
        img = Image.open(image_path)
        return _ocr_image(img)
    except Exception as e:
        logger.error(f"Image OCR Error: {e}")
        return ""


def extract_txt_content(txt_path: str) -> str:
    """Read a plain text file."""
    try:
        with open(txt_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        logger.error(f"TXT Read Error: {e}")
        return ""


# ================================================================
#  DOCUMENT REGISTRATION (called after download)
# ================================================================

async def process_and_store_document(
    user_id: int,
    file_path: str,
    file_name: str,
    file_type: str,   # "pdf", "txt", "image"
) -> dict:
    """
    Process an uploaded document, extract text, store in memory.
    Returns the doc metadata dict.
    """
    doc_id = f"{user_id}_{Path(file_path).stem}"

    pages: list[dict] = []

    if file_type == "pdf":
        pages = await asyncio.to_thread(extract_pdf_pages, file_path)
    elif file_type == "image":
        text = await asyncio.to_thread(extract_image_text, file_path)
        pages = [{"page_num": 1, "text": text, "text_normalized": normalize_arabic(text.lower()), "is_image": True}]
    elif file_type == "txt":
        content = await asyncio.to_thread(extract_txt_content, file_path)
        # Split TXT into ~2000-char "pages" for easier search
        chunk_size = 2000
        chunks = [content[i:i + chunk_size] for i in range(0, len(content), chunk_size)]
        if not chunks:
            chunks = [""]
        pages = [
            {"page_num": idx + 1, "text": chunk, "text_normalized": normalize_arabic(chunk.lower()), "is_image": False}
            for idx, chunk in enumerate(chunks)
        ]

    doc = {
        "doc_id": doc_id,
        "file_type": file_type,
        "file_path": file_path,
        "file_name": file_name,
        "pages": pages,
        "total_pages": len(pages),
    }

    # Store per user (keep last 5 documents)
    if user_id not in USER_DOCUMENTS:
        USER_DOCUMENTS[user_id] = []

    USER_DOCUMENTS[user_id].append(doc)
    if len(USER_DOCUMENTS[user_id]) > 5:
        old = USER_DOCUMENTS[user_id].pop(0)
        _cleanup_doc(old)

    logger.info(
        f"📄 Document stored: {file_name} ({file_type}) "
        f"- {len(pages)} pages for user {user_id}"
    )
    return doc


def _cleanup_doc(doc: dict):
    """Remove old document files from disk."""
    try:
        path = doc.get("file_path", "")
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


# ================================================================
#  PAGE SEARCH
# ================================================================

def search_pages_by_keyword(
    user_id: int,
    query: str,
    doc_index: int = -1,  # -1 = latest document
) -> list[dict]:
    """
    Search through a user's document pages with full Arabic normalization.
    Handles dialect variations, diacritics, letter form differences.
    Returns list of {"doc": doc_meta, "page_num": int, "text": str, "score": float}
    """
    docs = USER_DOCUMENTS.get(user_id, [])
    if not docs:
        return []

    if doc_index == -1:
        target_docs = [docs[-1]]
    elif 0 <= doc_index < len(docs):
        target_docs = [docs[doc_index]]
    else:
        target_docs = [docs[-1]]

    # Normalize and expand query
    query_normalized = normalize_arabic(query.lower())
    query_words = [w.strip() for w in query_normalized.split() if len(w.strip()) > 1]
    if not query_words:
        return []

    # Expand with Egyptian dialect synonyms
    expanded_words = expand_query_with_synonyms(query_words)
    
    # Extract roots for deeper matching (using Qalsadi dictionary)
    query_roots = {}
    for w in query_words:
        query_roots[w] = arabic_root(w)
    
    logger.info(f"🔍 بحث: {query_words} → توسيع: {expanded_words} | جذور: {query_roots}")

    results = []
    for doc in target_docs:
        for page in doc["pages"]:
            # Use pre-normalized text if available, otherwise normalize now
            page_text_norm = page.get("text_normalized", "")
            if not page_text_norm:
                page_text_norm = normalize_arabic(page["text"].lower())

            # Split page text into words for stem/root comparison
            page_words = set(page_text_norm.split())
            page_stems = {arabic_light_stem(w) for w in page_words}
            # Cache page roots for root-level matching (Qalsadi dictionary lookup)
            page_roots = set()
            for pw in page_words:
                if araby.is_arabicword(pw):
                    page_roots.add(arabic_root(pw))

            # Score: multi-level matching
            score = 0.0

            for w in query_words:
                # Level 1: Exact word match (highest confidence)
                if w in page_text_norm:
                    score += 3.0
                # Level 2: Stem match (Tashaphyne professional stemmer)
                else:
                    w_stem = arabic_light_stem(w)
                    if w_stem in page_stems:
                        score += 2.0
                    # Level 3: Root match (Qalsadi dictionary - matches across morphology)
                    # e.g., query "كتاب" root="كتب" matches "مكتوب" root="كتب"
                    elif query_roots.get(w) in page_roots and len(query_roots.get(w, '')) >= 2:
                        score += 1.8
                    # Level 4: Substring match — stem inside page word or vice versa
                    elif len(w_stem) >= 3:
                        for pw in page_words:
                            if w_stem in pw or pw in w and len(pw) >= 3:
                                score += 1.5
                                break

            # Synonym matches (lower weight)
            for w in expanded_words:
                if w not in query_words:
                    if w in page_text_norm:
                        score += 1.5
                    else:
                        w_stem = arabic_light_stem(w)
                        if w_stem in page_stems:
                            score += 1.0
                        elif len(w_stem) >= 3:
                            for pw in page_words:
                                if w_stem in pw or pw in w and len(pw) >= 3:
                                    score += 0.5
                                    break

            # Bonus: consecutive words found (phrase match)
            if len(query_words) >= 2:
                phrase = ' '.join(query_words)
                if phrase in page_text_norm:
                    score += 3.0

            if score > 0:
                results.append({
                    "doc": doc,
                    "page_num": page["page_num"],
                    "text": page["text"],
                    "score": score,
                    "is_image": page.get("is_image", False),
                })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def get_page_by_number(
    user_id: int,
    page_num: int,
    doc_index: int = -1,
) -> Optional[dict]:
    """Get a specific page by number from the user's document.
    page_num=-1 means last page.
    """
    docs = USER_DOCUMENTS.get(user_id, [])
    if not docs:
        return None

    doc = docs[doc_index] if -1 <= doc_index < len(docs) else docs[-1]

    # Handle "last page" (-1)
    if page_num == -1 and doc["pages"]:
        last = doc["pages"][-1]
        return {"doc": doc, **last}

    for page in doc["pages"]:
        if page["page_num"] == page_num:
            return {"doc": doc, **page}
    return None


# ================================================================
#  PAGE EXPORT (original format)
# ================================================================

def extract_pdf_page_as_pdf(pdf_path: str, page_numbers: list[int], output_path: str) -> str:
    """
    Extract specific pages from a PDF and save as a new PDF.
    page_numbers are 1-indexed.
    Returns the output file path.
    """
    try:
        src = fitz.open(pdf_path)
        dst = fitz.open()

        for pn in page_numbers:
            idx = pn - 1
            if 0 <= idx < len(src):
                dst.insert_pdf(src, from_page=idx, to_page=idx)

        dst.save(output_path)
        dst.close()
        src.close()
        return output_path
    except Exception as e:
        logger.error(f"PDF Page Extraction Error: {e}")
        return ""


def extract_pdf_page_as_image(pdf_path: str, page_num: int, output_path: str) -> str:
    """
    Render a single PDF page as a high-quality PNG image.
    page_num is 1-indexed.
    """
    try:
        doc = fitz.open(pdf_path)
        idx = page_num - 1
        if 0 <= idx < len(doc):
            pix = doc[idx].get_pixmap(dpi=200)
            pix.save(output_path)
            doc.close()
            return output_path
        doc.close()
    except Exception as e:
        logger.error(f"PDF→Image Error: {e}")
    return ""


# ================================================================
#  QUERY PARSER - understand what user wants
# ================================================================

# Egyptian number words → digits
_EGYPTIAN_NUMBERS = {
    'واحد': 1, 'اتنين': 2, 'تلاته': 3, 'تلاتة': 3, 'ثلاثة': 3, 'ثلاث': 3,
    'اربعه': 4, 'اربعة': 4, 'أربعة': 4, 'أربع': 4,
    'خمسه': 5, 'خمسة': 5, 'خمس': 5,
    'سته': 6, 'ستة': 6, 'ست': 6,
    'سبعه': 7, 'سبعة': 7, 'سبع': 7,
    'تمنيه': 8, 'تمانية': 8, 'ثمانية': 8, 'تمانيه': 8, 'ثماني': 8,
    'تسعه': 9, 'تسعة': 9, 'تسع': 9,
    'عشره': 10, 'عشرة': 10, 'عشر': 10,
    'الاول': 1, 'الأول': 1, 'الاولي': 1, 'الأولى': 1, 'أول': 1, 'اول': 1,
    'التاني': 2, 'الثاني': 2, 'التانيه': 2, 'الثانية': 2, 'تاني': 2, 'ثاني': 2,
    'التالت': 3, 'الثالث': 3, 'التالته': 3, 'الثالثة': 3, 'تالت': 3, 'ثالث': 3,
    'الرابع': 4, 'الرابعه': 4, 'الرابعة': 4, 'رابع': 4,
    'الخامس': 5, 'الخامسه': 5, 'الخامسة': 5, 'خامس': 5,
    'السادس': 6, 'السادسه': 6, 'السادسة': 6, 'سادس': 6,
    'السابع': 7, 'السابعه': 7, 'السابعة': 7, 'سابع': 7,
    'التامن': 8, 'الثامن': 8, 'تامن': 8, 'ثامن': 8,
    'التاسع': 9, 'التاسعه': 9, 'التاسعة': 9, 'تاسع': 9,
    'العاشر': 10, 'العاشره': 10, 'العاشرة': 10, 'عاشر': 10,
    'الاخيره': -1, 'الأخيرة': -1, 'الاخيرة': -1, 'الاخير': -1, 'الأخير': -1,
    'اخر': -1, 'آخر': -1,
}


def _extract_number_from_text(text: str) -> int | None:
    """
    Extract a page number from Arabic text, handling both digits and words.
    e.g. "الصفحة التالتة" → 3, "صفحة ١٥" → 15, "ص 5" → 5
    """
    # Try Arabic-Indic numerals (٠١٢٣٤٥٦٧٨٩)
    arabic_indic = re.search(r'[٠-٩]+', text)
    if arabic_indic:
        num_str = arabic_indic.group()
        return int(num_str.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789')))

    # Try Western digits
    western = re.search(r'\d+', text)
    if western:
        return int(western.group())

    # Try Egyptian number words
    text_norm = normalize_arabic(text.lower())
    for word, num in _EGYPTIAN_NUMBERS.items():
        if normalize_arabic(word) in text_norm:
            return num

    return None


def parse_document_query(text: str) -> dict:
    """
    Parse Arabic/Egyptian dialect text to understand document queries.
    Supports فصحى + مصري + شامي variations.
    Returns: {"action": "search"|"page"|"list"|"unknown", "query": str, "page_num": int|None}
    """
    text = text.strip()
    text_norm = normalize_arabic(text.lower())

    # ── Pattern: explicit page number request ──
    # "الصفحة 5", "صفحة 5", "page 5", "ص 5", "ص5"
    # "الصفحة التالتة", "الورقة الأولى", "بيدج 3"
    # BUT NOT "الصفحة اللي بتتكلم عن..." — that's a search!
    _search_indicators = re.compile(r'(?:اللي|الي|اللى|بتتكلم|بيتكلم|فيها|فيه|بتاع[ته]?|عن)')

    page_patterns = [
        r'(?:^|\s)(?:الصفح[ةه]|صفح[ةه]|الورق[ةه]|ورق[ةه]|بيدج)\s+(.+)',
        r'(?:^|\s)ص\s+(.+)',  # standalone ص (not inside words)
        r'page\s*(.+)',
        r'(?:افتحلي|افتح لي|افتح)\s*(?:صفح[ةه]|الصفح[ةه]|ورق[ةه])\s*(.+)',
        r'(?:روح|خدني|وديني)\s*(?:على|ل|لـ)?\s*(?:صفح[ةه]|الصفح[ةه]|ورق[ةه])\s*(.+)',
    ]
    for pat in page_patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            after_text = m.group(1).strip()
            # If what follows looks like a search clause, skip page extraction
            if _search_indicators.search(after_text):
                break  # Fall through to search patterns
            num = _extract_number_from_text(after_text)
            if num is not None:
                return {"action": "page", "query": text, "page_num": num}

    # ── Pattern: chapter/section request (map to search) ──
    # "الفصل الأول", "الباب التاني", "الجزء التالت"
    chapter_patterns = [
        r'(?:الفصل|الباب|الجزء|القسم|الوحد[ةه]|المحور|الشابتر|chapter)\s*(.+)',
    ]
    for pat in chapter_patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            # Try to get page number or fall back to search
            num = _extract_number_from_text(m.group(1))
            section_word = re.match(r'(\S+)', text).group(1) if re.match(r'(\S+)', text) else ''
            query = f"{section_word} {m.group(1).strip()}"
            return {"action": "search", "query": query.strip(), "page_num": None}

    # ── Pattern: list all pages / index (must be BEFORE generic search) ──
    list_patterns = [
        r'(?:كل الصفحات|عدد الصفحات|الفهرس|المحتويات|كام صفح[ةه]|فيها كام)',
        r'(?:فهرس\s+(?:الملف|الكتاب|المستند)|محتويات\s+(?:الملف|الكتاب|المستند))',
        r'(?:ما\s+(?:هي\s+)?محتويات|ما\s+(?:هو\s+)?فهرس)',
        r'(?:اعرض\s+(?:لي\s+)?(?:فهرس|الفهرس|محتويات|المحتويات))',
        r'(?:كم\s+(?:عدد\s+)?(?:الصفحات|صفح[ةه]))',
        r'(?:index|all pages|contents|table of contents)',
        r'(?:ايه الملف ده|ايه الكتاب ده|ملخص الملف|عرفني على الملف)',
        r'(?:ايه الملف|ايه الكتاب|ايه ده|عايز اعرف الملف|عن الملف)',
    ]
    for pat in list_patterns:
        if re.search(pat, text_norm, re.IGNORECASE):
            return {"action": "list", "query": "", "page_num": None}

    # ── Pattern: search for topic ──
    # Full Egyptian dialect + فصحى support
    search_triggers = [
        # Direct search commands
        r'(?:دور|ابحث|بحث|search)\s*(?:عن|على|في|لي)?\s*(.*)',
        # فصحى — "أريد / أعطني / اعرض لي" formal request
        r'(?:أريد|اريد|أرغب في|أود)\s*(?:الصفح[ةه]\s*)?(?:التي|الذي|التى)?\s*(?:تتحدث|يتحدث|تتكلم|يتكلم|تشرح|يشرح|توضح|يوضح)?\s*(?:عن|في|حول)?\s*(.*)',
        r'(?:أعطني|اعطني|أعطيني|زودني|مدني)\s*(?:الصفح[ةه]|الجزء|المقطع|القسم)?\s*(?:التي|الذي|التى)?\s*(?:تتحدث|يتحدث|تشرح|يشرح)?\s*(?:عن|في|حول)?\s*(?:المتعلق[ةه]?\s*(?:بـ?|ب))?\s*(.*)',
        r'(?:اعرض|عرض)\s+(?:لي\s+)?(?:المحتوى|الجزء|القسم|الصفح[ةه])?\s*(?:الخاص[ةه]?|المتعلق[ةه]?)?\s*(?:بـ?|ب)?\s*(.*)',
        # فصحى — "ما هو / ما هي" question
        r'(?:ما\s+(?:هو|هي|هى)?)\s+(?:تعريف|شرح|معنى|مفهوم)\s*(.*)',
        # فصحى — "هل يوجد / أين يوجد" existence/location
        r'(?:هل\s+(?:يوجد|توجد|هناك))\s*(.*)',
        r'(?:أين|اين)\s*(?:يوجد|توجد|يقع|نجد|أجد)?\s*(.*)',
        # "عايز / عاوز" pattern — THE Egyptian way
        r'(?:عايز|عاوز|محتاج|نفسي في)\s*(?:الصفح[ةه]|الورق[ةه]|الجزء|المكان)?\s*(?:الي|اللي|اللى|الى|إلي)?\s*(?:بتتكلم|بيتكلم|فيها|فيه|عن|بتاعت?)?\s*(.*)',
        # "هات / وريني / جيبلي" — request pattern
        r'(?:هات|وريني|جيبلي|جيب لي|طلعلي|طلع لي|ورني|فرجني)\s*(?:الي|اللي|اللى|الصفح[ةه]|الجزء)?\s*(?:بتتكلم|بيتكلم|فيها|فيه|عن|بتاعت?)?\s*(.*)',
        # "فين" — location question
        r'(?:فين|وين|مكان)\s*(?:الي|اللي)?\s*(?:بيتكلم|بتتكلم)?\s*(?:عن|في)?\s*(.*)',
        # "شوفلي / بصلي" — look up
        r'(?:شوفلي|شوف لي|بصلي|بص لي|دورلي|دور لي)\s*(?:على|عن|في)?\s*(.*)',
        # "قولي / كلمني" — tell me about
        r'(?:قولي|قول لي|كلمني|احكيلي|أخبرني|اخبرني)\s*(?:عن|على|بخصوص)?\s*(.*)',
        # "ايه الي" — what is about
        r'(?:ايه|إيه|ايش)\s*(?:الي|اللي)?\s*(?:مكتوب|موجود|مذكور)?\s*(?:عن|في|فيها)?\s*(.*)',
    ]
    for pat in search_triggers:
        m = re.search(pat, text, re.IGNORECASE)
        if m and m.group(1).strip():
            return {"action": "search", "query": m.group(1).strip(), "page_num": None}

    # ── Default: treat as search if user has docs ──
    if len(text) > 2:
        return {"action": "search", "query": text, "page_num": None}

    return {"action": "unknown", "query": text, "page_num": None}


def get_user_docs_summary(user_id: int) -> str:
    """Get a summary of all documents stored for a user."""
    docs = USER_DOCUMENTS.get(user_id, [])
    if not docs:
        return ""

    lines = []
    for i, doc in enumerate(docs):
        lines.append(f"  {i+1}. 📄 {doc['file_name']} ({doc['total_pages']} صفحة)")
    return "\n".join(lines)
