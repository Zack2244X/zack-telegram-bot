"""Natural Language Processing Engine for Arabic and English text."""

import re
import math
import logging
from collections import Counter

import nltk
try:
    nltk.data.find('corpora/stopwords')
except LookupError:
    print("⬇️ جاري تحميل قاموس NLTK الضروري...")
    nltk.download('stopwords')
    nltk.download('punkt')
from nltk.corpus import stopwords

# Arabic NLP professional libraries
import pyarabic.araby as araby
from tashaphyne.stemming import ArabicLightStemmer
try:
    from arabic_stop_words import STOP_WORDS as ARABIC_STOP_WORDS_SET
    _HAS_ARABIC_STOPS = True
except ImportError:
    ARABIC_STOP_WORDS_SET = set()
    _HAS_ARABIC_STOPS = False

logger = logging.getLogger(__name__)

# Global stemmer instance
_NLP_STEMMER = ArabicLightStemmer()


class NLPEngine:
    def __init__(self):
        self.core_stops, self.soft_stops = self._build_stopwords()

    def _build_stopwords(self):
        core = set(stopwords.words('arabic'))
        core.update(stopwords.words('english'))
        # Add comprehensive Arabic stopwords from arabic-stop-words library
        if _HAS_ARABIC_STOPS and ARABIC_STOP_WORDS_SET:
            core.update(ARABIC_STOP_WORDS_SET)
        soft = {
            "ده", "دي", "اللي", "عشان", "يعني", "بس", "ممكن", "عايز", "ايه", "ليه",
            "كده", "خلاص", "شيء", "جدا", "كتير", "شوية", "ولا", "لو", "طب", "بقى", "يا",
            "عارف", "فاهم", "بص", "شوف", "أصل", "أصلا", "طبعا", "فعلا", "مثلا",
            "حاجة", "بتاع", "بتاعة", "خالص", "كمان", "برضو", "عامل", "شايف", "سامع",
            "زي", "أوي", "انك", "انه", "انها", "عليك", "علينا", "بيقول", "بنقول",
            "طيب", "أكيد", "تمام", "ماشي", "يلا", "دلوقتي", "النهاردة", "امبارح",
            "السلام", "عليكم", "ورحمة", "الله", "وبركاته"
        }
        return core, soft

    def clean_text(self, text):
        """Clean Arabic text using PyArabic professional normalization."""
        if not text:
            return ""
        # Professional diacritics removal via PyArabic
        text = araby.strip_tashkeel(text)
        text = araby.strip_tatweel(text)
        # Normalize hamza forms
        text = araby.normalize_hamza(text)
        # Remove non-Arabic/non-English chars
        text = re.sub(r'[^\u0600-\u06FF\sa-zA-Z0-9]', ' ', text)
        return re.sub(r'\s+', ' ', text).strip()

    def smart_sample(self, text, max_len=25000):
        if len(text) <= max_len:
            return text
        half = max_len // 2
        return f"{text[:half]}\n\n... [SAMPLED] ...\n\n{text[-half:]}"

    def extract_weighted_keywords(self, text, lang="EGY"):
        cleaned = text.lower() if lang == "ENG" else self.clean_text(text)
        stops = set(stopwords.words('english')) if lang == "ENG" else self.core_stops
        words = cleaned.split()
        if not words:
            return {}

        # For Arabic, use Tashaphyne stemmer to group word variants
        if lang != "ENG":
            stem_map = {}  # stem -> list of original forms
            for w in words:
                if w in stops or len(w) < 2 or w.isdigit():
                    continue
                if w in self.soft_stops:
                    continue
                if araby.is_arabicword(w):
                    _NLP_STEMMER.light_stem(w)
                    stem = _NLP_STEMMER.get_stem() or w
                else:
                    stem = w
                stem_map.setdefault(stem, []).append(w)

            # Score by stem frequency (groups morphological variants)
            weighted = {}
            for stem, forms in stem_map.items():
                count = len(forms)
                freq = count / len(words)
                if count >= 2 and freq < 0.20:
                    # Use most common form as the representative word
                    representative = Counter(forms).most_common(1)[0][0]
                    weighted[representative] = count * math.log(len(stem) + 1)
            return dict(sorted(weighted.items(), key=lambda x: x[1], reverse=True)[:200])
        else:
            counts = Counter(words)
            weighted = {}
            for w, c in counts.items():
                freq = c / len(words)
                if w in stops or len(w) < 2 or w.isdigit():
                    continue
                if c >= 2 and freq < 0.20:
                    weighted[w] = c * math.log(len(w) + 1)
            return dict(sorted(weighted.items(), key=lambda x: x[1], reverse=True)[:200])


# Global instance
nlp_engine = NLPEngine()
