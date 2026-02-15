"""Voice/Audio analysis handler: transcription pipeline."""

import os
import time
import shutil
import asyncio
import logging

from telegram import Update
from telegram.ext import ContextTypes

from config.settings import tele_client, BOT_TOKEN, DOWNLOAD_DIR
from engines.audio_engine import ffmpeg_stream_split, safe_transcribe, AudioEngine
from engines.ai_engine import AIEngine

logger = logging.getLogger(__name__)


async def handle_voice_analysis(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Full audio transcription pipeline handler."""
    user = update.effective_user
    message = update.message

    # 1. Check for /text command or direct voice message
    is_command = message.text and message.text.startswith('/text')

    # Group vs private logic
    if message.chat.type in ['group', 'supergroup']:
        if not (is_command and message.reply_to_message):
            return
        media_source = message.reply_to_message
        if not (media_source.voice or media_source.audio):
            await message.reply_text("⚠️ يا وحش لازم تعمل ريبلاي على ملف صوت أو فويس نوت!")
            return
    else:
        media_source = message.reply_to_message if (is_command and message.reply_to_message) else message
        if not (media_source.voice or media_source.audio):
            if is_command:
                await message.reply_text("⚠️ ابعت الملف أو اعمل ريبلاي عليه باستخدام /text.")
            return

    msg = await message.reply_text("🚀 V60 Infinity: جاري صيد الملف وبدء الفرم...")
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")

    media = media_source.voice or media_source.audio
    file_size_mb = (media.file_size / (1024 * 1024)) if media.file_size else 0

    full_path = ""
    chunk_dir = ""
    txt_path = ""

    try:
        downloads_path = str(DOWNLOAD_DIR)
        if not os.path.exists(downloads_path):
            os.makedirs(downloads_path, mode=0o777, exist_ok=True)

        ext = ".ogg" if media_source.voice else os.path.splitext(media.file_name or "")[1] or ".mp3"
        full_path = os.path.join(downloads_path, f"v_{user.id}_{int(time.time())}{ext}")
        chunk_dir = os.path.join(downloads_path, f"chunks_{user.id}_{int(time.time())}")

        downloaded_path = None

        # A. Download (large files via Telethon)
        if file_size_mb > 20:
            if not tele_client.is_connected():
                await tele_client.start(bot_token=BOT_TOKEN)

            await msg.edit_text(f"📡 جاري فحص الشات لصيد بصمة ملفك ({file_size_mb:.1f}MB)...")

            try:
                chat_peer = await tele_client.get_input_entity(update.effective_chat.id)
                target_msg = None

                async for m in tele_client.iter_messages(chat_peer, limit=15):
                    if m.media and m.file:
                        m_size_mb = m.file.size / (1024 * 1024)
                        if abs(m_size_mb - file_size_mb) < 0.1:
                            target_msg = m
                            break

                if target_msg:
                    def callback(current, total):
                        if total > 0 and (current / total * 100) % 10 < 1:
                            print(f"📥 Downloading: {current/1024/1024:.1f}MB / {total/1024/1024:.1f}MB")

                    downloaded_path = await tele_client.download_media(
                        target_msg,
                        file=full_path,
                        progress_callback=callback
                    )
                else:
                    logger.error("❌ فشل صيد الملف: البصمة غير متطابقة.")
                    await msg.edit_text("❌ مش قادر ألقط ملفك الأصلي.")
                    return

            except Exception as e:
                logger.error(f"Hunter Error: {e}")
                await msg.edit_text(f"❌ خطأ فني في الوصول للملف: {e}")
                return
        else:
            file_obj = await media.get_file()
            await file_obj.download_to_drive(full_path)
            downloaded_path = full_path

        if not downloaded_path or not os.path.exists(full_path) or os.path.getsize(full_path) < 100:
            await msg.edit_text("❌ فشل التحميل أو الملف تالف.")
            return

        # B. Split and compress (FFmpeg)
        await msg.edit_text("🎛️ تم السحب بنجاح! جاري التقطيع والتحويل (Opus)...")
        chunk_files = await asyncio.to_thread(ffmpeg_stream_split, full_path, chunk_dir, segment_time=60)

        if not chunk_files:
            await msg.edit_text("❌ فشل تقسيم الملف (FFmpeg Error).")
            return

        # C. Sequential transcription with context
        await msg.edit_text(f"📦 جاري الفرم الذكي لـ {len(chunk_files)} قطعة صوتية...")

        transcriptions = []
        prev_text = ""
        for i, cp in enumerate(chunk_files):
            text = await safe_transcribe(cp, prev_text=prev_text)
            transcriptions.append(text)
            if text:
                prev_text = text
            if len(chunk_files) > 2:
                await msg.edit_text(f"📦 تم تفريغ {i+1}/{len(chunk_files)} قطعة...")

        # D. Assembly
        valid_transcriptions = [t for t in transcriptions if t and t.strip()]
        full_text_structured = "\n\n".join(valid_transcriptions)

        # E. Final report and text export
        if full_text_structured.strip():
            await msg.edit_text("📄 جاري تجهيز الملف النصي النهائي...")

            data = await AIEngine.analyze_text(full_text_structured)
            final_text = data.get('full_content', full_text_structured)
            summary_msg = data.get('summary', '✅ تم التفريغ بنجاح!')

            txt_filename = f"transcript_{user.id}_{int(time.time())}.txt"
            txt_path = os.path.join(downloads_path, txt_filename)

            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(final_text)

            final_response = (
                f"🦁 **تقرير التفريغ الفوري (V75):**\n"
                f"👤 المستخدم: {user.first_name}\n"
                f"📊 الحالة: تم الاستخراج بنجاح\n"
                f"💾 الحجم المعالج: {file_size_mb:.1f}MB\n\n"
                f"📝 **ملاحظة:** {summary_msg}\n\n"
                f"👇 **النص الكامل في الملف المرفق** 👇"
            )
            await update.message.reply_text(final_response, parse_mode="Markdown")

            with open(txt_path, 'rb') as doc:
                await update.message.reply_document(
                    document=doc,
                    caption="📄 النص الكامل للمحاضرة (بدون نقص حرف)",
                    filename="lecture_transcript.txt"
                )

            await msg.delete()
        else:
            await msg.edit_text("🔕 لم يتم استخراج أي نص قابل للقراءة من هذا الملف.")

    except Exception as e:
        logger.exception("💥 Fatal Error In Analysis:")
        if msg:
            await msg.edit_text(f"❌ حدث خطأ غير متوقع: {str(e)}")

    finally:
        if chunk_dir and os.path.exists(chunk_dir):
            try:
                shutil.rmtree(chunk_dir)
            except:
                pass
        if full_path and os.path.exists(full_path):
            try:
                os.remove(full_path)
            except:
                pass
        if txt_path and os.path.exists(txt_path):
            try:
                os.remove(txt_path)
            except:
                pass
