"""
Document handler: upload, search, and retrieve pages from PDF / TXT / Images.

User flow:
  1. User uploads a PDF / TXT / photo  →  bot processes & stores it
  2. User sends  "الصفحة 5"           →  bot returns page 5 in original format
  3. User sends  "دور عن الفصل التاني" →  bot finds matching pages & returns them
  4. User sends  /docs                 →  bot lists stored documents
"""

import os
import re
import time
import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config.settings import DOWNLOAD_DIR, tele_client, BOT_TOKEN
from engines.document_engine import (
    process_and_store_document,
    search_pages_by_keyword,
    get_page_by_number,
    extract_pdf_page_as_pdf,
    extract_pdf_page_as_image,
    parse_document_query,
    get_user_docs_summary,
    USER_DOCUMENTS,
    DOC_DIR,
)

logger = logging.getLogger(__name__)

# File extensions we accept
PDF_EXTENSIONS = {".pdf"}
TXT_EXTENSIONS = {".txt", ".text", ".md", ".csv", ".log"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}


def _detect_file_type(file_name: str) -> str | None:
    """Detect file type from extension."""
    ext = os.path.splitext(file_name or "")[1].lower()
    if ext in PDF_EXTENSIONS:
        return "pdf"
    if ext in TXT_EXTENSIONS:
        return "txt"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    return None


# ================================================================
#  DOCUMENT UPLOAD HANDLER
# ================================================================

async def handle_document_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles uploaded documents (PDF, TXT) and photos.
    Extracts text, stores in memory for later search.
    """
    message = update.message
    if not message:
        return

    user = update.effective_user
    user_id = user.id
    file_path = ""

    try:
        # ── Determine source: document or photo ──
        if message.document:
            doc = message.document
            file_name = doc.file_name or "unknown_file"
            file_type = _detect_file_type(file_name)
            file_size_mb = (doc.file_size / (1024 * 1024)) if doc.file_size else 0

            if not file_type:
                # Not a supported document type — skip (let other handlers deal with it)
                return

            msg = await message.reply_text(
                f"📥 **جاري استقبال الملف:** `{file_name}`\n"
                f"📦 الحجم: {file_size_mb:.1f}MB\n"
                f"⏳ انتظر شوية...",
                parse_mode="Markdown"
            )

            # Download
            ext = os.path.splitext(file_name)[1]
            file_path = os.path.join(str(DOC_DIR), f"doc_{user_id}_{int(time.time())}{ext}")

            if file_size_mb > 20:
                # Large file → Telethon
                downloaded = await _download_via_telethon(
                    update, file_size_mb, file_path, msg
                )
                if not downloaded:
                    return
            else:
                file_obj = await doc.get_file()
                await file_obj.download_to_drive(file_path)

        elif message.photo:
            # Telegram sends multiple sizes; grab the largest
            photo = message.photo[-1]
            file_name = f"photo_{user_id}_{int(time.time())}.jpg"
            file_type = "image"
            file_size_mb = (photo.file_size / (1024 * 1024)) if photo.file_size else 0

            msg = await message.reply_text(
                "📸 **جاري استقبال الصورة ومعالجتها بالـ OCR...**",
                parse_mode="Markdown"
            )

            file_path = os.path.join(str(DOC_DIR), file_name)
            file_obj = await photo.get_file()
            await file_obj.download_to_drive(file_path)

        else:
            return

        # ── Verify download ──
        if not file_path or not os.path.exists(file_path) or os.path.getsize(file_path) < 50:
            await msg.edit_text("❌ فشل تحميل الملف أو الملف تالف.")
            return

        # ── Process & store ──
        await msg.edit_text("🔍 **جاري تحليل المحتوى واستخراج النصوص...**", parse_mode="Markdown")

        doc_meta = await process_and_store_document(
            user_id=user_id,
            file_path=file_path,
            file_name=file_name,
            file_type=file_type,
        )

        total_pages = doc_meta["total_pages"]
        pages_with_text = sum(1 for p in doc_meta["pages"] if p["text"].strip())
        ocr_pages = sum(1 for p in doc_meta["pages"] if p.get("is_image", False))

        # ── Build response ──
        type_emoji = {"pdf": "📕", "txt": "📝", "image": "🖼️"}.get(file_type, "📄")

        response = (
            f"{type_emoji} **تم حفظ الملف بنجاح!**\n\n"
            f"📄 **الاسم:** `{file_name}`\n"
            f"📊 **عدد الصفحات:** {total_pages}\n"
            f"✅ **صفحات فيها نص:** {pages_with_text}\n"
        )

        if ocr_pages > 0:
            response += f"🔎 **صفحات OCR (مصورة):** {ocr_pages}\n"

        response += (
            f"\n💡 **دلوقتي تقدر تسألني:**\n"
            f"  • `الصفحة 3` — أجيبلك صفحة معينة\n"
            f"  • `دور عن [موضوع]` — أدورلك على الصفحات المتعلقة\n"
            f"  • `هات الي بتتكلم عن [كذا]` — أجيبلك كل الصفحات\n"
            f"  • `/docs` — قائمة ملفاتك المحفوظة"
        )

        # Show first page preview (max 300 chars)
        if doc_meta["pages"] and doc_meta["pages"][0]["text"].strip():
            preview = doc_meta["pages"][0]["text"][:300].strip()
            if preview:
                response += f"\n\n📖 **معاينة الصفحة الأولى:**\n> {preview}..."

        await msg.edit_text(response, parse_mode="Markdown")

    except Exception as e:
        logger.exception("💥 Document Upload Error:")
        try:
            await msg.edit_text(f"❌ حصل خطأ أثناء معالجة الملف: {str(e)[:200]}")
        except Exception:
            pass


async def _download_via_telethon(update, file_size_mb, file_path, msg):
    """Download large files via Telethon."""
    try:
        if not tele_client.is_connected():
            await tele_client.start(bot_token=BOT_TOKEN)

        await msg.edit_text(f"📡 ملف كبير ({file_size_mb:.1f}MB) — جاري التحميل عبر Telethon...")

        chat_peer = await tele_client.get_input_entity(update.effective_chat.id)
        target_msg = None

        async for m in tele_client.iter_messages(chat_peer, limit=10):
            if m.media and m.file:
                m_size_mb = m.file.size / (1024 * 1024)
                if abs(m_size_mb - file_size_mb) < 0.1:
                    target_msg = m
                    break

        if target_msg:
            await tele_client.download_media(target_msg, file=file_path)
            return True
        else:
            await msg.edit_text("❌ مش قادر أوصل للملف. جرب تبعته تاني.")
            return False

    except Exception as e:
        logger.error(f"Telethon Download Error: {e}")
        await msg.edit_text(f"❌ خطأ في التحميل: {str(e)[:200]}")
        return False


# ================================================================
#  DOCUMENT QUERY HANDLER (search / get page)
# ================================================================

async def handle_document_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handle text messages that are document queries.
    Called from the main message handler when user has stored docs.
    Returns True if the query was handled, False otherwise.
    """
    message = update.message
    if not message or not message.text:
        return False

    user_id = update.effective_user.id
    text = message.text.strip()

    # Check if user has any documents
    docs = USER_DOCUMENTS.get(user_id, [])
    if not docs:
        return False

    parsed = parse_document_query(text)

    if parsed["action"] == "unknown":
        return False

    # ── ACTION: Get specific page ──
    if parsed["action"] == "page":
        return await _handle_page_request(update, context, parsed["page_num"])

    # ── ACTION: Search for topic ──
    if parsed["action"] == "search":
        return await _handle_search_request(update, context, parsed["query"])

    # ── ACTION: List pages ──
    if parsed["action"] == "list":
        return await _handle_list_request(update, context)

    return False


async def _handle_page_request(
    update: Update, context: ContextTypes.DEFAULT_TYPE, page_num: int
) -> bool:
    """Send a specific page to the user in its original format."""
    user_id = update.effective_user.id
    page_data = get_page_by_number(user_id, page_num)

    if not page_data:
        await update.message.reply_text(
            f"❌ الصفحة {page_num} مش موجودة. الملف فيه {USER_DOCUMENTS[user_id][-1]['total_pages']} صفحة بس."
        )
        return True

    doc = page_data["doc"]
    msg = await update.message.reply_text(f"⏳ جاري تجهيز الصفحة {page_num}...")

    try:
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="upload_document")

        if doc["file_type"] == "pdf":
            await _send_pdf_page(update, doc, page_num, page_data, msg)

        elif doc["file_type"] == "image":
            # Single image doc — send the original
            if os.path.exists(doc["file_path"]):
                with open(doc["file_path"], "rb") as f:
                    await update.message.reply_photo(
                        photo=f,
                        caption=f"🖼️ صفحة {page_num} من {doc['file_name']}"
                    )
                await msg.delete()
            else:
                await msg.edit_text("❌ الملف الأصلي مش موجود على السيرفر.")

        elif doc["file_type"] == "txt":
            text = page_data.get("text", "")
            if text:
                header = f"📝 **صفحة {page_num} من** `{doc['file_name']}`:\n\n"
                for i in range(0, len(text), 4000):
                    chunk = text[i:i + 4000]
                    if i == 0:
                        await update.message.reply_text(header + chunk, parse_mode="Markdown")
                    else:
                        await update.message.reply_text(chunk)
                await msg.delete()
            else:
                await msg.edit_text(f"📭 الصفحة {page_num} فاضية.")

    except Exception as e:
        logger.error(f"Page Request Error: {e}")
        await msg.edit_text(f"❌ حصل خطأ: {str(e)[:200]}")

    return True


async def _send_pdf_page(update, doc, page_num, page_data, msg):
    """Send a PDF page as both a PDF file and an image."""
    ts = int(time.time())
    user_id = update.effective_user.id

    # 1. Send as extracted PDF
    pdf_out = os.path.join(str(DOC_DIR), f"page_{user_id}_{ts}.pdf")
    result = extract_pdf_page_as_pdf(doc["file_path"], [page_num], pdf_out)

    if result and os.path.exists(pdf_out):
        with open(pdf_out, "rb") as f:
            await update.message.reply_document(
                document=f,
                caption=f"📕 صفحة {page_num} من {doc['file_name']}",
                filename=f"page_{page_num}.pdf"
            )
        os.remove(pdf_out)

    # 2. Also send as image for quick preview
    img_out = os.path.join(str(DOC_DIR), f"page_{user_id}_{ts}.png")
    result = extract_pdf_page_as_image(doc["file_path"], page_num, img_out)

    if result and os.path.exists(img_out):
        with open(img_out, "rb") as f:
            await update.message.reply_photo(
                photo=f,
                caption=f"🖼️ معاينة صفحة {page_num}"
            )
        os.remove(img_out)

    # 3. Send text content if available
    text = page_data.get("text", "").strip()
    if text:
        header = f"📝 **نص صفحة {page_num}:**\n\n"
        preview = text[:3000]
        await update.message.reply_text(
            header + preview + ("\n\n..." if len(text) > 3000 else ""),
            parse_mode="Markdown"
        )

    await msg.delete()


async def _handle_search_request(
    update: Update, context: ContextTypes.DEFAULT_TYPE, query: str
) -> bool:
    """Search through the user's document and return matching pages."""
    user_id = update.effective_user.id

    msg = await update.message.reply_text(f"🔍 جاري البحث عن: **{query}**...", parse_mode="Markdown")

    results = search_pages_by_keyword(user_id, query)

    if not results:
        await msg.edit_text(
            f"📭 ملقيتش حاجة عن **\"{query}\"** في ملفاتك.\n\n"
            f"💡 جرب كلمات مختلفة أو أقصر.",
            parse_mode="Markdown"
        )
        return True

    # Limit to top 5 results
    top_results = results[:5]
    doc = top_results[0]["doc"]

    response = f"📚 **نتائج البحث عن:** \"{query}\"\n"
    response += f"📄 **الملف:** `{doc['file_name']}`\n"
    response += f"🔎 **تم العثور على {len(results)} صفحة متطابقة**\n\n"

    for r in top_results:
        pn = r["page_num"]
        preview = r["text"][:200].strip().replace("\n", " ")
        response += f"📌 **صفحة {pn}** (تطابق: {r['score']})\n"
        response += f"> {preview}...\n\n"

    response += "💡 **ابعتلي رقم الصفحة عشان أجيبهالك كاملة.**\n"
    response += "مثال: `الصفحة 5`"

    await msg.edit_text(response, parse_mode="Markdown")

    # If only 1 result, auto-send it
    if len(results) == 1:
        await _handle_page_request(update, context, results[0]["page_num"])

    # If it's a PDF, send all matching pages as one PDF
    elif doc["file_type"] == "pdf" and len(results) <= 10:
        page_nums = [r["page_num"] for r in results]
        ts = int(time.time())
        pdf_out = os.path.join(str(DOC_DIR), f"search_{user_id}_{ts}.pdf")

        result_path = extract_pdf_page_as_pdf(doc["file_path"], page_nums, pdf_out)
        if result_path and os.path.exists(pdf_out):
            pages_str = ", ".join(str(p) for p in page_nums)
            with open(pdf_out, "rb") as f:
                await update.message.reply_document(
                    document=f,
                    caption=f"📕 الصفحات المتعلقة بـ \"{query}\": [{pages_str}]",
                    filename=f"search_results.pdf"
                )
            os.remove(pdf_out)

    return True


async def _handle_list_request(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """List all stored documents and their page counts."""
    user_id = update.effective_user.id
    summary = get_user_docs_summary(user_id)

    if not summary:
        await update.message.reply_text("📭 مفيش ملفات محفوظة. ابعتلي PDF أو صورة أو ملف نصي!")
        return True

    response = (
        f"📚 **ملفاتك المحفوظة:**\n\n"
        f"{summary}\n\n"
        f"💡 ابعتلي رقم صفحة أو موضوع عشان أدورلك عليه!"
    )
    await update.message.reply_text(response, parse_mode="Markdown")
    return True


# ================================================================
#  /docs COMMAND
# ================================================================

async def docs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /docs command — list stored documents."""
    await _handle_list_request(update, context)
