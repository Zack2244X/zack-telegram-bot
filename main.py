#!/usr/bin/env python3
"""
Zack Bot V80 - Entry Point
Modular Telegram bot with AI chat, audio transcription,
video extraction, and streaming proxy.
"""

import time
import subprocess

from aiohttp import web
from telegram.ext import (
    ApplicationBuilder, MessageHandler, filters,
    CommandHandler, CallbackQueryHandler
)
from telegram.request import HTTPXRequest

# === Config must be imported first (sets up logging + audioop patch) ===
from config.settings import BOT_TOKEN, tele_client

# === Core ===
from core.database import init_db
from utils.network import get_session, GLOBAL_SESSION

# === Proxy ===
from proxy.stream_server import start_proxy_server

# === Handlers ===
from handlers.commands import start_command, set_mode_handler
from handlers.voice import handle_voice_analysis
from handlers.url import handle_url_mode_callback
from handlers.message import handle_message
from handlers.document import handle_document_upload, docs_command

# === Browser cleanup references ===
from scraper.browser import GLOBAL_BROWSER, GLOBAL_PLAYWRIGHT


def ensure_searxng_running():
    """Start SearXNG Docker container if not already running."""
    print("🔍 جاري فحص خوادم البحث المحلية...")

    try:
        subprocess.run(["systemctl", "is-active", "--quiet", "docker"], check=True)
    except subprocess.CalledProcessError:
        print("⚠️ خدمة Docker متوقفة. جاري التشغيل...")
        subprocess.run(["sudo", "systemctl", "start", "docker"])
        time.sleep(2)

    searxng_path = "/home/zack/searxng-docker"
    try:
        print("🚀 إطلاق محركات SearXNG...")
        subprocess.run(
            f"cd {searxng_path} && sudo docker compose up -d",
            shell=True, check=True
        )
        print("✅ سيرفر البحث يعمل بنجاح!")
        time.sleep(5)
    except Exception as e:
        print(f"❌ فشل تشغيل سيرفر البحث: {e}")
        print("⚠️ البوت سيعمل، لكن البحث قد لا يستجيب.")


if __name__ == '__main__':
    # 1. Start essential services (Redis)
    print("🛠️ جاري فحص الخدمات الأساسية للنظام...")
    try:
        status = subprocess.run(
            ["systemctl", "is-active", "redis-server"],
            capture_output=True, text=True
        )
        if status.stdout.strip() != "active":
            print("🔄 خدمة redis-server متوقفة، جاري تشغيلها...")
            subprocess.run(["sudo", "service", "redis-server", "start"], check=True)
            print("✅ تم تشغيل redis-server بنجاح.")
        else:
            print("✅ خدمة redis-server تعمل بالفعل.")
    except Exception as e:
        print(f"⚠️ تحذير في إدارة الخدمات: {e}")

    # 2. Start SearXNG
    try:
        ensure_searxng_running()
    except Exception as e:
        print(f"⚠️ فشل تشغيل SearXNG: {e}")

    # 3. Telegram bot configuration
    beast_request = HTTPXRequest(
        connect_timeout=60,
        read_timeout=60,
        write_timeout=60
    )

    # 4. Post-initialization (async startup sequence)
    async def post_init(application):
        print("🔧 جاري تشغيل تسلسل الإقلاع الرقمي (Async Startup)...")

        # a. Global HTTP Session
        try:
            await get_session()
            print("✅ الجلسة العالمية (HTTP Session) جاهزة للعمل.")
        except Exception as e:
            print(f"❌ فشل تهيئة الجلسة العالمية: {e}")

        # b. Proxy server
        try:
            runner = start_proxy_server()
            await runner.setup()
            site = web.TCPSite(runner, '0.0.0.0', 8080)
            await site.start()
            print("📡 سيرفر البروكسي انطلق بنجاح على 0.0.0.0:8080 (VLC Ready).")
        except Exception as e:
            print(f"⚠️ فشل تشغيل البروكسي: {e}")

        # c. Database
        try:
            await init_db()
            print("✅ قاعدة بيانات zack جاهزة ومحدثة.")
        except Exception as e:
            print(f"❌ فشل تشغيل قاعدة البيانات: {e}")

        # d. Telethon
        try:
            if not tele_client.is_connected():
                await tele_client.connect()
            if not await tele_client.is_user_authorized():
                print("🚀 جاري تهيئة نظام التليثون (Bot Mode)...")
                await tele_client.start(bot_token=BOT_TOKEN)
            me = await tele_client.get_me()
            print(f"✅ نظام التليثون جاهز! (Logged in as: {me.username})")
        except Exception as e:
            print(f"⚠️ تحذير: فشل التليثون (سيعمل البوت بحدود 20MB فقط): {e}")

    # 5. Graceful shutdown
    async def post_shutdown(application):
        """Clean up all resources on bot shutdown."""
        print("🛑 جاري إغلاق جميع الموارد بشكل نظيف...")

        from utils.network import GLOBAL_SESSION
        if GLOBAL_SESSION and not GLOBAL_SESSION.closed:
            await GLOBAL_SESSION.close()
            print("  ✅ HTTP Session مغلقة.")

        if GLOBAL_BROWSER:
            try:
                await GLOBAL_BROWSER.close()
                print("  ✅ Playwright Browser مغلق.")
            except Exception:
                pass
        if GLOBAL_PLAYWRIGHT:
            try:
                await GLOBAL_PLAYWRIGHT.stop()
                print("  ✅ Playwright Engine متوقف.")
            except Exception:
                pass

        if tele_client.is_connected():
            await tele_client.disconnect()
            print("  ✅ Telethon Client مفصول.")

        print("🛑 تم إغلاق جميع الموارد بنجاح.")

    # 6. Build application
    app = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .request(beast_request)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    # === Register handlers ===

    # Commands
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("bad", set_mode_handler))
    app.add_handler(CommandHandler("good", set_mode_handler))
    app.add_handler(CommandHandler("normal", set_mode_handler))

    # Audio transcription
    app.add_handler(CommandHandler("text", handle_voice_analysis))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice_analysis))

    # Document management
    app.add_handler(CommandHandler("docs", docs_command))
    app.add_handler(MessageHandler(
        filters.Document.PDF | filters.Document.MimeType("text/plain") |
        filters.Document.MimeType("text/markdown") | filters.Document.MimeType("text/csv"),
        handle_document_upload
    ))
    app.add_handler(MessageHandler(filters.PHOTO, handle_document_upload))

    # URL mode callbacks
    app.add_handler(CallbackQueryHandler(handle_url_mode_callback, pattern=r'^url_mode\|'))

    # Master message handler (text, search, AI chat)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # 7. Launch banner
    print("-" * 50)
    print("🚀 محرك zack V80 انطلق الآن بأقصى سرعة..")
    print("⚡ المحرك الأساسي: SambaNova (Qwen3-235B)")
    print("🛡️ الحماية: Direct ISP Connection (No Tor)")
    print("🔊 الصوت: Telethon Unbound (Ready)")
    print("🌐 البحث: SearXNG Integrated")
    print("📡 البروكسي: Streaming Service on Port 8080")
    print("-" * 50)

    # Start polling
    app.run_polling(drop_pending_updates=True)
