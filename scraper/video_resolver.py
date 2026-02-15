"""Video URL resolution: yt-dlp integration, link cleaning, and hybrid orchestration."""

from __future__ import annotations

import os
import re
import asyncio
import logging
from typing import Optional
from urllib.parse import urlparse

import httpx
import yt_dlp

from config.exceptions import VideoExtractionError
from scraper.sniffer import sniff_direct_video

logger = logging.getLogger(__name__)

_DESKTOP_UA: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


async def resolve_direct_link(
    server_url: str,
) -> tuple[Optional[str], Optional[str]]:
    """Resolve shortened URLs and wrappers to direct links."""
    final_url: str = server_url

    # 1. Resolve redirects
    if "egibest.net/embeds" in server_url or "myvidplay" in server_url:
        try:
            headers = {"User-Agent": _DESKTOP_UA}
            async with httpx.AsyncClient(
                headers=headers, follow_redirects=True, timeout=8
            ) as client:
                resp = await client.head(server_url)
                if str(resp.url) != server_url:
                    final_url = str(resp.url)
                    logger.info(f"🔄 Redirect resolved: {server_url[:40]} -> {final_url[:40]}")
        except Exception as e:
            logger.debug(f"Redirect resolution failed: {e}")

    # 2. Doodstream pages are HTML, not video
    if "dood" in final_url.lower():
        logger.info(f"⚠️ Doodstream page detected (not video): {final_url[:60]}")
        return None, None

    # 3. MyVidPlay pages
    if "myvidplay" in final_url.lower():
        logger.info(f"⚠️ MyVidPlay page detected (not video): {final_url[:60]}")
        return None, None

    # 4. Try yt-dlp extraction
    ydl_opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "format": "best",
        "nocheckcertificate": True,
        "http_headers": {
            "Referer": server_url,
            "User-Agent": _DESKTOP_UA,
        },
    }

    try:
        info = await asyncio.to_thread(
            lambda: yt_dlp.YoutubeDL(ydl_opts).extract_info(final_url, download=False)
        )
        if info and info.get("url"):
            return info.get("url"), info.get("title", "Video")
    except Exception as e:
        logger.debug(f"yt-dlp resolve failed: {e}")

    # 5. Return cleaned URL as fallback
    if final_url != server_url:
        return final_url, "Cleaned URL (fallback)"

    return None, None


async def get_stream_with_ytdlp(
    url: str,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Deep decryption engine using yt-dlp.

    Returns:
        (direct_url, cookies, user_agent) or (None, None, None)
    """
    # Skip egibest embeds
    if "egibest" in url.lower() and ("embeds" in url.lower() or "embed" in url.lower()):
        logger.warning(f"⚠️ Skipping egibest embed: {url[:60]}")
        return None, None, None

    # Normalize doodstream /e/ -> /d/
    if "dood" in url.lower() and "/e/" in url:
        url = url.replace("/e/", "/d/")
        logger.info("🔄 Doodstream URL normalized: /e/ -> /d/")

    # myvidplay -> doodstream
    if "myvidplay.com" in url.lower():
        url = url.replace("myvidplay.com", "doodstream.com")
        logger.info("🔄 MyVidPlay -> Doodstream redirect applied")

    # Vidbom embed normalization
    if "vidbom" in url.lower() and "/embed-" in url.lower():
        url = re.sub(r"/embed-([a-zA-Z0-9]+)", r"/\1", url)
        logger.info("🔄 Vidbom embed URL normalized")

    # Uqload embed normalization
    if "uqload" in url.lower() and "/embed-" in url.lower():
        url = re.sub(r"/embed-([a-zA-Z0-9]+)", r"/\1", url)
        logger.info("🔄 Uqload embed URL normalized")

    # Dynamic referer
    try:
        parsed_url = urlparse(url)
        dynamic_referer = f"{parsed_url.scheme}://{parsed_url.netloc}/"
    except Exception:
        dynamic_referer = "https://egibest.show/"

    ydl_opts: dict = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "nocheckcertificate": True,
        "ignoreerrors": True,
        "no_color": True,
        "geo_bypass": True,
        "http_headers": {
            "User-Agent": _DESKTOP_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Referer": dynamic_referer,
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "cross-site",
            "Connection": "keep-alive",
        },
        "allowed_extractors": ["default", "generic", "doodstream", "youtube", "vimeo"],
        "socket_timeout": 15,
        "retries": 3,
    }

    try:
        logger.info(f"🚀 Launching Deep Decryption for: {url[:60]}...")
        info = await asyncio.to_thread(
            lambda: yt_dlp.YoutubeDL(ydl_opts).extract_info(url, download=False)
        )

        if not info:
            logger.error(f"❌ Deep Decryption Failed: No info for {url[:60]}")
            return None, None, None

        direct_url: Optional[str] = info.get("url")

        # Search formats if URL not in root
        if not direct_url and "formats" in info:
            all_formats = [f for f in info["formats"] if f.get("url")]

            if all_formats:
                # Priority 1: combined video+audio
                combined = [
                    f
                    for f in all_formats
                    if f.get("vcodec", "none") != "none" and f.get("acodec", "none") != "none"
                ]
                if combined:
                    best_format = combined[-1]
                    direct_url = best_format.get("url")
                    logger.info(f"📺 Selected combined format: {best_format.get('format_id', '?')}")
                else:
                    # Priority 2: video only
                    video_only = [
                        f for f in all_formats if f.get("vcodec", "none") != "none"
                    ]
                    if video_only:
                        best_format = video_only[-1]
                        direct_url = best_format.get("url")
                        logger.info(
                            f"📺 Selected video-only format: {best_format.get('format_id', '?')}"
                        )
                    else:
                        # Priority 3: any format
                        best_format = all_formats[-1]
                        direct_url = best_format.get("url")
                        logger.info(
                            f"📺 Selected fallback format: {best_format.get('format_id', '?')}"
                        )

        if not direct_url:
            logger.warning(f"⚠️ Direct link not found for {url[:60]}")
            return None, None, None

        # Extract session data
        ytdl_headers = info.get("http_headers", {})
        cookies: str = ytdl_headers.get("Cookie", "")
        if not cookies and "cookies" in info:
            cookies = info.get("cookies", "")
        user_agent: str = ytdl_headers.get("User-Agent", _DESKTOP_UA)

        logger.info("💎 [SUCCESS] Deep Decryption Complete!")
        return direct_url, cookies, user_agent

    except Exception as e:
        logger.error(f"❌ Critical Deep Decryptor Error for {url[:60]}: {e!s}")

    return None, None, None


async def smart_video_extractor(
    url: str,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Hybrid Orchestrator: Sniffer + yt-dlp coordination.

    Returns:
        (Direct_URL, Cookie_String, User_Agent)
    """
    # Phase 1: Browser Sniffer
    direct_url, cookies = await sniff_direct_video(url)

    if direct_url:
        video_extensions = [".m3u8", ".mp4", ".ts", ".m4s", ".mpd", ".webm", ".mkv", ".avi", ".flv"]
        r_lower = direct_url.lower().split("?")[0]
        has_video_extension = any(r_lower.endswith(ext) for ext in video_extensions)

        video_path_indicators = [
            ".m3u8", ".mp4", ".ts", ".m4s", ".mpd",
            "playlist", "master", "segment", "chunk",
            "video", "stream", "media", "hls",
            "/v/", "/s/", "index.m3u8",
        ]
        has_video_indicator = any(ind in direct_url.lower() for ind in video_path_indicators)

        known_video_cdns = [
            "cdn", "cloud", "storage", "deliver", "akamai",
            "fastly", "cloudfront", "bunny", "vcdn",
        ]
        is_cdn_url = any(cdn in direct_url.lower() for cdn in known_video_cdns)

        if has_video_extension or has_video_indicator or is_cdn_url:
            logger.info(f"✅ Sniffer captured video: {direct_url[:70]}...")
            return direct_url, cookies, _DESKTOP_UA

        # HEAD check for content-type
        try:
            async with httpx.AsyncClient(
                timeout=5, verify=False, follow_redirects=True
            ) as client:
                head_resp = await client.head(
                    direct_url,
                    headers={"User-Agent": _DESKTOP_UA, "Referer": url},
                )
                ct = head_resp.headers.get("content-type", "").lower()
                if any(x in ct for x in ["video/", "mpegurl", "octet-stream", "mp4", "dash"]):
                    logger.info(f"✅ HEAD confirmed video: {ct}")
                    return direct_url, cookies, _DESKTOP_UA
                else:
                    logger.warning(f"⚠️ Sniffer URL has non-video content-type: {ct}")
        except Exception as e:
            logger.debug(f"HEAD check failed: {e}")
            logger.info(f"✅ Accepting sniffer URL despite HEAD failure: {direct_url[:60]}...")
            return direct_url, cookies, _DESKTOP_UA

    # Phase 2: yt-dlp Backup
    logger.info("🔄 Sniffer exhausted, deploying yt-dlp backup unit...")
    direct_url, cookies, ua = await get_stream_with_ytdlp(url)

    if direct_url:
        if not ua or len(ua) < 20:
            ua = _DESKTOP_UA
        return direct_url, cookies, ua

    logger.warning(f"❌ All extraction methods failed for: {url[:50]}")
    return None, None, None


async def download_media(url: str) -> tuple[Optional[str], Optional[str]]:
    """Download media from any platform using yt-dlp."""
    import time

    timestamp: int = int(time.time())
    output_template: str = f"downloads/{timestamp}_%(title)s.%(ext)s"

    ydl_opts: dict = {
        "format": "best[ext=mp4]/best",
        "outtmpl": output_template,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "max_filesize": 50 * 1024 * 1024,
    }

    try:
        if not os.path.exists("downloads"):
            os.makedirs("downloads")

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = await asyncio.to_thread(ydl.extract_info, url, download=True)
            filename: str = ydl.prepare_filename(info)
            return filename, info.get("title", "فيديو")

    except Exception as e:
        logger.error(f"Download Error: {e}")
        return None, None
