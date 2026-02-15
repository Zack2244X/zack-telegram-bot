"""Main message handler: routes messages to appropriate sub-handlers."""

import os
import re
import time
import logging
from collections import defaultdict

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from core.database import load_semantic_memory
from core.session_manager import session_manager
from engines.ai_engine import get_beast_response
from engines.voice_engine import generate_beast_voice, split_audio_file
from handlers.search import search_web_for_beast
from handlers.document import handle_document_query

logger = logging.getLogger(__name__)

# Per-user state
USER_FLOOD_CONTROL = defaultdict(list)
BOT_CACHE = {"id": None, "username": None}


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Master message handler: routes text, URLs, search, and AI chat."""
    if not update.message:
        return

    text_raw = update.message.text or update.message.caption or ""
    if not text_raw:
        return

    user_id = update.effective_user.id
    now = time.time()
    text_low = text_raw.strip().lower()

    # 2. Flood control
    USER_FLOOD_CONTROL.setdefault(user_id, [])
    USER_FLOOD_CONTROL[user_id] = [t for t in USER_FLOOD_CONTROL[user_id] if now - t < 10]
    if len(USER_FLOOD_CONTROL[user_id]) > 8:
        await update.message.reply_text("⛔ كفاية يا وحش، خد ريست!")
        return
    USER_FLOOD_CONTROL[user_id].append(now)

    # 3. Update bot cache
    if not BOT_CACHE.get("username"):
        me = await context.bot.get_me()
        BOT_CACHE["id"], BOT_CACHE["username"] = me.id, me.username

    # 4. URL detection
    urls = re.findall(r'(https?://\S+)', text_raw)
    if urls:
        if not any(text_low.startswith(t) for t in ["بحث", "سيرش", "/voice"]):
            target_url = urls[0]
            context.user_data['pending_url'] = target_url

            keyboard = [
                [
                    InlineKeyboardButton("🎬 فيديو", callback_data="url_mode|video"),
                    InlineKeyboardButton("🖼 صور", callback_data="url_mode|images")
                ],
                [
                    InlineKeyboardButton("📝 نص", callback_data="url_mode|text"),
                    InlineKeyboardButton("🔥 كل حاجة", callback_data="url_mode|all")
                ],
            ]
            await update.message.reply_text(
                "⚙️ **عايز أجيبلك إيه من اللينك ده؟**",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
            return

    # 5. Search commands
    if text_low.startswith(("يوتيوب", "فيديو لـ", "شرح لـ")):
        query = text_raw
        for t in ["يوتيوب", "فيديو لـ", "شرح لـ"]:
            query = query.replace(t, "")
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
        search_results, _ = await search_web_for_beast(f"site:youtube.com {query.strip()}")
        await update.message.reply_text(search_results, disable_web_page_preview=True)
        return

    if text_low.startswith(("هات صورة لـ", "صورة لـ", "وريني صورة")):
        query = text_raw
        for t in ["هات صورة لـ", "صورة لـ", "وريني صورة"]:
            query = query.replace(t, "")
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="upload_photo")
        _, image_url = await search_web_for_beast(query.strip())
        if image_url:
            try:
                await update.message.reply_photo(
                    photo=image_url,
                    caption=f"📸 دي الصورة اللي طلبتها لـ {query.strip()}"
                )
            except:
                await update.message.reply_text("⚠️ الرابط شغال بس تليجرام مش عارف يسحب الصورة، جرب تاني.")
        else:
            await update.message.reply_text("دورت كتير ملقتش صورة مناسبة، جرب تغير الاسم.")
        return

    # 6. Manual voice (/voice command)
    if text_low.startswith("/voice") and update.message.reply_to_message:
        target_text = update.message.reply_to_message.text
        if target_text:
            await context.bot.send_chat_action(
                chat_id=update.effective_chat.id, action="record_voice"
            )
            original_path = await generate_beast_voice(target_text)
            if original_path and os.path.exists(original_path):
                parts = split_audio_file(original_path, chunk_duration_sec=40)
                for i, part in enumerate(parts):
                    try:
                        with open(part, "rb") as voice_file:
                            await update.message.reply_voice(
                                voice=voice_file, caption=f"🎙️ مقطع {i+1}"
                            )
                        if part != original_path:
                            os.remove(part)
                    except Exception as e:
                        logger.error(f"Voice send error: {e}")
                if os.path.exists(original_path):
                    os.remove(original_path)
        return

    # 7. AI Chat Engine
    is_mentioned = f"@{BOT_CACHE.get('username')}" in text_raw
    is_reply_to_bot = (
        update.message.reply_to_message
        and update.message.reply_to_message.from_user.id == BOT_CACHE.get("id")
    )

    # Skip if not addressed in groups
    if update.message.chat.type != "private" and not (is_mentioned or is_reply_to_bot):
        return

    clean_text = text_raw.replace(f"@{BOT_CACHE.get('username', '')}", "").strip()
    if not clean_text or clean_text.startswith("/"):
        return

    # 7a. Document query check (before AI chat)
    doc_handled = await handle_document_query(update, context)
    if doc_handled:
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")

    # Fetch memory and generate response
    semantic_mem = await load_semantic_memory(user_id, clean_text)
    response_text = await get_beast_response(user_id, clean_text, semantic_mem)

    # Save to session
    await session_manager.add_message(user_id, "user", clean_text)
    await session_manager.add_message(user_id, "assistant", response_text)

    # Split long responses
    for i in range(0, len(response_text), 4000):
        await update.message.reply_text(response_text[i:i + 4000])

    # 8. Auto voice for voice-trigger keywords
    if any(trigger in clean_text for trigger in ["سجل", "انطق", "صوت"]):
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, action="record_voice"
        )
        v_path = await generate_beast_voice(response_text)
        if v_path and os.path.exists(v_path):
            v_parts = split_audio_file(v_path, chunk_duration_sec=40)
            for part in v_parts:
                with open(part, "rb") as vf:
                    await update.message.reply_voice(voice=vf)
                if part != v_path:
                    os.remove(part)
            if os.path.exists(v_path):
                os.remove(v_path)
