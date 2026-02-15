"""URL processing handler: scraping, video extraction, and media delivery."""

from __future__ import annotations

import io
import re
import time
import asyncio
import random
import logging
import urllib.parse
from typing import Any, Optional

from telegram import Update, InputMediaPhoto, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

import yt_dlp

from core.stream_session import StreamSessionManager
from scraper.html_extractor import scrape_url_comprehensive
from scraper.video_resolver import smart_video_extractor, resolve_direct_link, get_stream_with_ytdlp
from utils.network import get_local_ip

logger = logging.getLogger(__name__)


async def handle_url_mode_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle user selection from interactive URL mode menu."""
    query = update.callback_query
    await query.answer()

    data: str = query.data
    if not data.startswith("url_mode|"):
        return

    parts = data.split("|", 2)
    if len(parts) < 2:
        return

    mode: str = parts[1]
    url: Optional[str] = context.user_data.pop("pending_url", None)

    if not url:
        await query.edit_message_text("⚠️ انتهت صلاحية الطلب. ابعت اللينك تاني.")
        return

    mode_labels: dict[str, str] = {
        "video": "🎬 فيديو",
        "images": "🖼 صور",
        "text": "📝 نص",
        "all": "🔥 كل حاجة",
    }
    await query.edit_message_text(
        f"✅ اختيارك: **{mode_labels.get(mode, mode)}**\n🤖 جاري الفحص الشامل...",
        parse_mode="Markdown",
    )

    context.user_data["url_mode"] = mode
    context.user_data["status_msg"] = query.message
    await handle_smart_url_v130(update, context, url)


async def handle_smart_url_v130(
    update: Update, context: ContextTypes.DEFAULT_TYPE, url: str
) -> None:
    """Main URL processing pipeline."""
    chat_id: int = update.effective_chat.id
    mode: str = context.user_data.pop("url_mode", "all")
    msg = context.user_data.pop("status_msg", None)
    if not msg:
        msg = await update.effective_message.reply_text(
            "🤖 جاري الفحص الشامل واختراق حماية السيرفرات (V1300)... ⏳"
        )

    # 1. Quick yt-dlp check for direct video
    vlc_link: Optional[str] = None
    ydl_opts: dict = {
        "quiet": True,
        "skip_download": True,
        "format": "best",
        "connect_timeout": 10,
        "ignoreerrors": True,
    }

    try:
        info = await asyncio.to_thread(
            lambda: yt_dlp.YoutubeDL(ydl_opts).extract_info(url, download=False)
        )
        if info:
            vlc_link = info.get("url")
    except Exception:
        pass

    if vlc_link and mode in ("video", "all"):
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"🎬 **فيديو مباشر اكتشفه النظام:**\n`{vlc_link}`",
            parse_mode="Markdown",
        )

    # 2. Full page scraping
    data: dict[str, Any] = await scrape_url_comprehensive(url)

    # Text extraction
    if mode in ("text", "all"):
        if data.get("text") and len(data["text"]) > 50:
            try:
                bio_txt = io.BytesIO(data["text"].encode("utf-8"))
                bio_txt.name = f"story_{int(time.time())}.txt"
                await context.bot.send_document(
                    chat_id=chat_id,
                    document=bio_txt,
                    caption="📝 تفاصيل المحتوى المستخرج",
                )
            except Exception:
                pass

    # 3. Video processing with Sniffer + SID
    scraped_videos: list[dict[str, str]] = data.get("videos", [])

    if scraped_videos and mode in ("video", "all"):
        await msg.edit_text(
            f"🕵️‍♂️ تم كشف {len(scraped_videos)} سيرفر.. جاري اعتراض الروابط وحقن الهوية... 🎯"
        )

        direct_found: list[dict[str, str]] = []
        web_links: list[str] = []
        max_sniff_count: int = 4

        for i, v in enumerate(scraped_videos[:max_sniff_count]):
            original_url: str = v.get("url", "")
            server_name: str = v.get("title", f"Server {i + 1}")

            # Hybrid engine
            sniffed_url, sniffed_cookies, sniffed_ua = await smart_video_extractor(original_url)

            # Fallback resolver
            if not sniffed_url:
                sniffed_url, _ = await resolve_direct_link(original_url)
                sniffed_cookies = ""
                sniffed_ua = (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )

            # Deep decode for embed pages
            if sniffed_url:
                if any(x in sniffed_url.lower() for x in ["dood", "/e/", "embed", "vdo.ai"]):
                    logger.info(f"🔍 Deep Decoding triggered for: {server_name}...")
                    direct_url, extra_cookies, extra_ua = await get_stream_with_ytdlp(sniffed_url)

                    if direct_url:
                        sniffed_url = direct_url
                        if extra_cookies:
                            sniffed_cookies = extra_cookies
                        if extra_ua:
                            sniffed_ua = extra_ua
                        logger.info("💎 Deep Decoding Success!")
                    else:
                        clean_link = (
                            sniffed_url.replace("/e/", "/d/") if "dood" in sniffed_url else sniffed_url
                        )
                        web_links.append(f"⚠️ **{server_name} (يحتاج متصفح):**\n`{clean_link}`")
                        sniffed_url = None

                # Final video validation
                if sniffed_url:
                    url_lower = sniffed_url.lower()
                    video_indicators = [
                        ".m3u8", ".mp4", ".ts", ".m4s", ".mpd", ".webm",
                        "playlist", "master", "segment", "chunk",
                        "video", "stream", "media", "hls", "/v/", "/s/",
                    ]
                    non_video_indicators = [
                        "dood", "/d/", "/e/", "embed", "myvidplay",
                        "egibest", "watch", "vidbom.com/e", "uqload.com/e",
                    ]

                    is_video = any(ind in url_lower for ind in video_indicators)
                    is_html_page = (
                        any(ind in url_lower for ind in non_video_indicators) and not is_video
                    )

                    if is_html_page:
                        logger.warning(f"🚫 URL is HTML page: {sniffed_url[:60]}")
                        web_links.append(
                            f"⚠️ **{server_name} (يحتاج متصفح):**\n`{sniffed_url}`"
                        )
                    else:
                        session_payload: dict[str, Any] = {
                            "url": sniffed_url,
                            "cookie": sniffed_cookies,
                            "ua": sniffed_ua,
                            "referer": original_url,
                        }
                        new_sid: str = StreamSessionManager.create_session(session_payload)
                        direct_found.append({"sid": new_sid, "name": server_name})
                        logger.info(f"✅ Session for {server_name} | SID: {new_sid[:8]}...")
            else:
                clean_link = (
                    original_url.replace("/e/", "/d/") if "dood" in original_url else original_url
                )
                web_links.append(f"⚠️ **{server_name} (يحتاج متصفح):**\n`{clean_link}`")

        # Fallback: try main page sniff
        if not direct_found:
            logger.info(f"🔄 Individual embeds failed. Trying main page: {url[:60]}...")
            main_sniffed, main_cookies, main_ua = await smart_video_extractor(url)
            if main_sniffed:
                session_payload = {
                    "url": main_sniffed,
                    "cookie": main_cookies or "",
                    "ua": main_ua or "Mozilla/5.0",
                    "referer": url,
                }
                new_sid = StreamSessionManager.create_session(session_payload)
                direct_found.append({"sid": new_sid, "name": "Main Page Server"})
                logger.info(f"✅ Main page sniff success! SID: {new_sid[:8]}...")

        # Filter: prefer CDN over m3u8 (token expiry)
        if len(direct_found) > 1:
            has_cdn = any(
                not (StreamSessionManager.get_session_data(item["sid"]) or {})
                .get("url", "")
                .endswith(".m3u8")
                for item in direct_found
            )
            if has_cdn:
                filtered: list[dict[str, str]] = []
                for item in direct_found:
                    sess = StreamSessionManager.get_session_data(item["sid"])
                    if sess and sess.get("url", "").endswith(".m3u8"):
                        logger.info(f"🧹 Filtered out m3u8: {item['name']}")
                    else:
                        filtered.append(item)
                if filtered:
                    direct_found = filtered

        # Generate and send results
        if direct_found:
            current_ip: str = get_local_ip()
            bot_url: str = f"http://{current_ip}:8080"

            m3u_lines: list[str] = ["#EXTM3U"]
            final_direct_msg: str = "🚀 **تم اختراق الحماية بنجاح (Elite V15000):**\n\n"
            valid_video_count: int = 0

            for item in direct_found:
                sid = item.get("sid", "").strip()
                server_name = item.get("name", "Unknown Server")
                if not sid:
                    continue

                proxy_link: str = f"{bot_url}/stream?sid={sid}"
                valid_video_count += 1

                final_direct_msg += f"✅ **{server_name}**\n`{proxy_link}`\n\n"
                m3u_lines.append(f"#EXTINF:-1,{server_name} [ZACK ENGINE]")
                m3u_lines.append(proxy_link)

            m3u_lines.append("")
            m3u_content: str = "\n".join(m3u_lines)

            if valid_video_count > 0:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=final_direct_msg,
                    parse_mode="Markdown",
                    disable_web_page_preview=True,
                )

                bio_m3u = io.BytesIO(m3u_content.encode("utf-8"))
                bio_m3u.name = f"Zack_Elite_Watch_{int(time.time())}.m3u"

                await context.bot.send_document(
                    chat_id=chat_id,
                    document=bio_m3u,
                    caption=(
                        "📂 **ملف التشغيل الذكي جاهز!**\n\n"
                        "🔹 افتحه باستخدام تطبيق VLC أو MX Player.\n"
                        "🔹 الرابط محمي بنظام الجلسات المشفرة (SID).\n"
                        "🔹 الجلسة صالحة لمدة 10 دقائق وتتجدد تلقائياً.\n\n"
                        "🎬 مشاهدة ممتعة يا وحش الكالي!"
                    ),
                )
                logger.info(f"📤 Dispatched {valid_video_count} elite links via SID protocol.")
            else:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="🔕 تم العثور على محاولات بث، ولكنها لم تتخطَ معايير الجودة والأمان.",
                )

        if web_links:
            web_msg: str = "🌐 **روابط مشاهدة (تحتاج متصفح):**\n\n" + "\n\n".join(web_links)
            await context.bot.send_message(
                chat_id=chat_id,
                text=web_msg,
                parse_mode="Markdown",
                disable_web_page_preview=True,
            )

    elif not vlc_link and not data.get("images") and not data.get("gifs"):
        await msg.edit_text("🔕 لم يتم العثور على ميديا قابلة للسحب من هذا الرابط.")
        return

    # 4. GIF processing (new — send as animations)
    all_gifs: list[str] = data.get("gifs", [])
    if all_gifs and mode in ("images", "all"):
        await _send_gifs(context, chat_id, url, all_gifs)

    # 5. Image processing
    all_images: list[str] = data.get("images", [])
    if all_images and mode in ("images", "all"):
        await _send_images(context, chat_id, url, all_images, msg)

    # Cleanup status messages
    try:
        await msg.delete()
    except Exception:
        pass


async def _send_gifs(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    referer_url: str,
    gif_urls: list[str],
) -> None:
    """Download and send GIFs as Telegram animations."""
    import httpx

    headers: dict[str, str] = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": referer_url,
    }

    async with httpx.AsyncClient(
        timeout=15, follow_redirects=True, headers=headers, verify=False
    ) as client:
        for gif_url in gif_urls[:10]:
            try:
                if not gif_url.startswith("http"):
                    gif_url = urllib.parse.urljoin(referer_url, gif_url)
                r = await client.get(gif_url)
                if r.status_code == 200 and len(r.content) > 5000:
                    bio = io.BytesIO(r.content)
                    bio.name = f"gif_{random.randint(1000, 9999)}.gif"
                    await context.bot.send_animation(chat_id=chat_id, animation=bio)
                    await asyncio.sleep(0.5)
            except Exception as e:
                logger.debug(f"GIF send failed: {e}")


async def _send_images(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    referer_url: str,
    image_urls: list[str],
    msg: Any,
) -> None:
    """Download and send images as Telegram media groups."""
    import httpx

    await msg.edit_text(f"📊 جاري رفع {len(image_urls)} صورة وفلترة الصور الصغيرة... 🚀")

    headers: dict[str, str] = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": referer_url,
    }

    async with httpx.AsyncClient(
        timeout=15, follow_redirects=True, headers=headers, verify=False
    ) as client:

        async def dl_img(u: str) -> Optional[InputMediaPhoto]:
            try:
                if not u.startswith("http"):
                    u = urllib.parse.urljoin(referer_url, u)
                r = await client.get(u)
                if r.status_code == 200 and len(r.content) > 5000:
                    bio = io.BytesIO(r.content)
                    bio.name = f"img_{random.randint(1000, 9999)}.jpg"
                    return InputMediaPhoto(media=bio)
            except Exception:
                pass
            return None

        tasks = [dl_img(u) for u in image_urls]
        results = await asyncio.gather(*tasks)
        media_group: list[InputMediaPhoto] = [m for m in results if m]

    if media_group:
        for i in range(0, len(media_group), 10):
            try:
                await context.bot.send_media_group(
                    chat_id=chat_id, media=media_group[i : i + 10]
                )
                await asyncio.sleep(1)
            except Exception:
                pass
