"""Enhanced HTML content extraction: videos, images, GIFs, iframes, and text.

V500 — Universal media extraction engine:
- srcset / data-src / data-lazy / data-original attribute parsing
- <picture> / <source> tag support
- CSS background-image extraction
- Open Graph & Twitter Card meta images
- JSON-LD structured data media
- <video> / <source> direct tag extraction
- GIF separation from static images
- Expanded video server patterns
- JS variable patterns (hlsUrl, dashUrl, videoUrl, playbackUrl, streamUrl)
"""

from __future__ import annotations

import json
import re
import logging
import urllib.parse
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from scraper.browser import fetch_rendered_html_optimized
from scraper.image_handler import fetch_images_optimized

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VIDEO_EXTENSIONS: set[str] = {".m3u8", ".mp4", ".ts", ".m4s", ".mpd", ".webm", ".mkv", ".avi", ".flv"}

IMAGE_EXTENSIONS: set[str] = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".avif", ".svg"}

GIF_EXTENSIONS: set[str] = {".gif", ".gifv"}

JUNK_DOMAINS: list[str] = [
    "disqus.com", "comnto.com", "comment", "googleads",
    "doubleclick", "adsterra", "facebook.com", "twitter.com",
    "analytics", "syndication", "popads", "telemetry",
    "google.com/recaptcha", "recaptcha",
]

JUNK_EXTENSIONS: list[str] = [".js", ".css", ".json", ".xml", ".ico"]

VIDEO_SERVER_KEYWORDS: list[str] = [
    "vidbom", "uqload", "dood", "vdoe", "fembed", "stream", "embed",
    "player", "upstream", "vidoza", "mixdrop", "streamtape", "myvidplay",
    "filemoon", "voe.sx", "mp4upload", "vidmoly", "streamwish",
    "doodstream", "supervideo", "vido", "streamsb", "watchsb",
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _normalize_url(found_url: str, base_url: str) -> str:
    """Convert any found URL to a full absolute URL."""
    cleaned = found_url.strip().replace("\\/", "/")
    if cleaned.startswith("//"):
        cleaned = "https:" + cleaned
    elif cleaned.startswith("/"):
        parsed = urlparse(base_url)
        cleaned = f"{parsed.scheme}://{parsed.netloc}{cleaned}"
    elif not cleaned.startswith("http"):
        cleaned = urljoin(base_url, cleaned)
    return cleaned


def _is_junk_url(url_str: str) -> bool:
    """Filter out ads, scripts, tracking pixels."""
    path = url_str.split("?")[0].lower()
    if any(path.endswith(ext) for ext in JUNK_EXTENSIONS):
        return True
    return any(x in url_str.lower() for x in JUNK_DOMAINS)


def _parse_srcset(srcset: str) -> list[str]:
    """Parse srcset attribute and return list of image URLs."""
    urls: list[str] = []
    for entry in srcset.split(","):
        parts = entry.strip().split()
        if parts:
            urls.append(parts[0])
    return urls


# ---------------------------------------------------------------------------
# Video extraction
# ---------------------------------------------------------------------------


def extract_video_from_scripts(html_content: str, base_url: str) -> list[dict[str, str]]:
    """Extract video URLs from JavaScript code in HTML."""
    vids: list[dict[str, str]] = []
    base_clean = base_url.split("?")[0].rstrip("/")

    media_patterns: list[str] = [
        r'file["\']?\s*:\s*["\'](https?://[^"\']+\.(?:mp4|m3u8|mpd))["\']',
        r'source\s*src=["\'](https?://[^"\']+\.(?:mp4|m3u8|mpd))["\']',
        r'["\'](https?://[^"\']+\.m3u8(?:\?[^"\']*)?)["\']',
        r'["\'](https?://[^"\']+\.mp4(?:\?[^"\']*)?)["\']',
        r'["\'](https?://[^"\']+\.mpd(?:\?[^"\']*)?)["\']',
        r'["\'](//[^"\']+\.(?:mp4|m3u8|mpd)(?:\?[^"\']*)?)["\']',
        r'file["\']?\s*:\s*["\'](/[^"\']+\.(?:mp4|m3u8|mpd)(?:\?[^"\']*)?)["\']',
        r'source\s*src=["\'](/[^"\']+\.(?:mp4|m3u8|mpd)(?:\?[^"\']*)?)["\']',
        # New JS variable patterns
        r'(?:hls|dash|video|playback|stream|source)[Uu]rl["\']?\s*[:=]\s*["\'](https?://[^"\']+)["\']',
        r'(?:videoSrc|mediaSrc|hlsSrc|dashSrc)["\']?\s*[:=]\s*["\'](https?://[^"\']+)["\']',
        r'data-video-url=["\'](https?://[^"\']+)["\']',
        r'data-stream=["\'](https?://[^"\']+)["\']',
    ]

    server_patterns: list[str] = [
        r'["\'](https?://[^"\']+(?:'
        + "|".join(VIDEO_SERVER_KEYWORDS)
        + r')[^"\']*)["\']',
        r'iframe\s*src=["\'](https?://[^"\']+)["\']',
        r'["\'](//[^"\']+(?:'
        + "|".join(VIDEO_SERVER_KEYWORDS[:12])
        + r')[^"\']*)["\']',
        r'iframe\s*src=["\'](//[^"\']+)["\']',
        r"iframe\s*data-(?:src|url|lazy-src|lazy|original)=[\"'](https?://[^\"']+)[\"']",
        r"iframe\s*data-(?:src|url|lazy-src|lazy|original)=[\"'](//[^\"']+)[\"']",
    ]

    # Direct media search
    for p in media_patterns:
        for v in re.findall(p, html_content, re.IGNORECASE):
            clean_v = _normalize_url(v, base_url)
            if base_clean not in clean_v and not _is_junk_url(clean_v):
                vids.append({"title": "Direct Script Video", "url": clean_v})

    # Server search
    for p in server_patterns:
        for v in re.findall(p, html_content, re.IGNORECASE):
            clean_v = _normalize_url(v, base_url)
            if _is_junk_url(clean_v):
                continue
            if any(x in clean_v.lower() for x in VIDEO_SERVER_KEYWORDS):
                vids.append({"title": "Hidden Embed Server", "url": clean_v})

    # Deduplicate
    seen: set[str] = set()
    unique_vids: list[dict[str, str]] = []
    for v in vids:
        if v["url"] not in seen:
            unique_vids.append(v)
            seen.add(v["url"])

    return unique_vids


def extract_iframe_videos(soup: BeautifulSoup, base_url: str) -> list[dict[str, str]]:
    """Extract video server URLs from iframes."""
    videos: list[dict[str, str]] = []

    for iframe in soup.find_all("iframe"):
        src: str = (
            iframe.get("src")
            or iframe.get("data-src")
            or iframe.get("data-url")
            or iframe.get("data-lazy-src")
            or iframe.get("data-lazy")
            or iframe.get("data-original")
            or ""
        )
        src = src.strip()
        if not src:
            continue

        src = _normalize_url(src, base_url)

        url_path = src.split("?")[0].lower()
        if any(url_path.endswith(ext) for ext in JUNK_EXTENSIONS):
            continue
        if _is_junk_url(src):
            continue
        if any(x in src.lower() for x in VIDEO_SERVER_KEYWORDS):
            videos.append({"title": "Watch Server (Iframe)", "url": src})

    return videos


def extract_video_tags(soup: BeautifulSoup, base_url: str) -> list[dict[str, str]]:
    """Extract video URLs from <video> and <source> HTML tags."""
    videos: list[dict[str, str]] = []

    for video_tag in soup.find_all("video"):
        # Direct src on <video>
        src = video_tag.get("src") or video_tag.get("data-src") or ""
        if src:
            videos.append({"title": "HTML5 Video", "url": _normalize_url(src, base_url)})

        # <source> children
        for source in video_tag.find_all("source"):
            s_src = source.get("src") or source.get("data-src") or ""
            if s_src:
                videos.append({"title": "HTML5 Video Source", "url": _normalize_url(s_src, base_url)})

    return videos


# ---------------------------------------------------------------------------
# Image / GIF extraction
# ---------------------------------------------------------------------------


def extract_images_and_gifs(
    soup: BeautifulSoup, html_content: str, base_url: str
) -> tuple[list[str], list[str]]:
    """Extract images and GIFs separately from HTML.

    Returns:
        (images, gifs) — deduplicated lists of absolute URLs.
    """
    raw_images: list[str] = []
    raw_gifs: list[str] = []

    def _classify(url: str) -> None:
        """Put URL into the right bucket."""
        if not url:
            return
        url = _normalize_url(url, base_url)
        ext = url.split("?")[0].rsplit(".", 1)[-1].lower() if "." in url.split("?")[0] else ""
        if f".{ext}" in GIF_EXTENSIONS:
            raw_gifs.append(url)
        elif f".{ext}" in IMAGE_EXTENSIONS or ext == "":
            raw_images.append(url)

    # 1. <img> tags with all common attributes
    for img in soup.find_all("img"):
        for attr in ("src", "data-src", "data-lazy", "data-lazy-src", "data-original", "data-image"):
            val = img.get(attr)
            if val:
                _classify(val)
        # srcset
        srcset = img.get("srcset") or ""
        for u in _parse_srcset(srcset):
            _classify(u)

    # 2. <picture> / <source> tags
    for picture in soup.find_all("picture"):
        for source in picture.find_all("source"):
            srcset = source.get("srcset") or ""
            for u in _parse_srcset(srcset):
                _classify(u)
            src = source.get("src")
            if src:
                _classify(src)

    # 3. Open Graph & Twitter Card meta tags
    og_props = ["og:image", "og:image:secure_url", "twitter:image", "twitter:image:src"]
    for prop in og_props:
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        if tag and tag.get("content"):
            _classify(tag["content"])

    # 4. CSS background-image in inline styles
    for tag in soup.find_all(style=True):
        style_val: str = tag.get("style", "")
        for match in re.findall(r"background(?:-image)?\s*:\s*url\([\"']?([^\"')]+)[\"']?\)", style_val):
            _classify(match)

    # 5. <style> blocks
    for style_block in soup.find_all("style"):
        if style_block.string:
            for match in re.findall(
                r"background(?:-image)?\s*:\s*url\([\"']?([^\"')]+)[\"']?\)", style_block.string
            ):
                _classify(match)

    # 6. JSON-LD structured data
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            ld_data = json.loads(script.string or "")
            _extract_json_ld_images(ld_data, raw_images, base_url)
        except (json.JSONDecodeError, TypeError):
            pass

    # 7. Regex fallback for URLs in raw HTML
    for u in re.findall(r'https?://[^\s"\'<>]+?\.(?:jpg|jpeg|png|webp|avif)', html_content):
        raw_images.append(u)
    for u in re.findall(r'https?://[^\s"\'<>]+?\.gif(?:v)?(?:\?[^\s"\'<>]*)?', html_content):
        raw_gifs.append(u)

    # Deduplicate
    images = list(dict.fromkeys(raw_images))
    gifs = list(dict.fromkeys(raw_gifs))

    return images, gifs


def _extract_json_ld_images(
    data: Any, images: list[str], base_url: str
) -> None:
    """Recursively extract image URLs from JSON-LD data."""
    if isinstance(data, dict):
        for key in ("image", "thumbnailUrl", "thumbnail", "contentUrl", "logo"):
            val = data.get(key)
            if isinstance(val, str) and val.startswith("http"):
                images.append(val)
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item.startswith("http"):
                        images.append(item)
                    elif isinstance(item, dict) and item.get("url"):
                        images.append(item["url"])
            elif isinstance(val, dict) and val.get("url"):
                images.append(val["url"])
        for v in data.values():
            _extract_json_ld_images(v, images, base_url)
    elif isinstance(data, list):
        for item in data:
            _extract_json_ld_images(item, images, base_url)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


async def scrape_url_comprehensive(url: str) -> dict[str, Any]:
    """Full-spectrum URL scraper: text, images, GIFs, and videos.

    Returns dict with keys: title, text, images, gifs, videos
    """
    import httpx

    headers: dict[str, str] = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.google.com/",
    }

    html_content: str = ""
    used_js: bool = False

    # 1. Fast Check (HTTPX)
    try:
        async with httpx.AsyncClient(
            timeout=10, follow_redirects=True, headers=headers, verify=False
        ) as client:
            resp = await client.get(url)
            html_content = resp.text
    except Exception:
        html_content = ""

    soup = BeautifulSoup(html_content, "html.parser")
    fast_vid_check = re.search(r"\.(mp4|m3u8|mpd)", html_content)
    fast_iframe_check = soup.find("iframe")

    # Smart JS Trigger
    need_js: bool = (
        len(html_content) < 5000
        or "cloudflare" in html_content.lower()
        or "enable javascript" in html_content.lower()
        or "just a moment" in html_content.lower()
        or (not fast_vid_check and not fast_iframe_check)
    )

    if need_js:
        logger.info("⚡ [V500] Switching to Optimized JS Rendering...")
        rendered = await fetch_rendered_html_optimized(url)
        if rendered:
            html_content = rendered
            soup = BeautifulSoup(html_content, "html.parser")
            used_js = True

    if not html_content:
        return {"title": "Error", "text": "", "images": [], "gifs": [], "videos": []}

    # 2. Extract title
    title: str = soup.title.string.strip() if soup.title and soup.title.string else "Result"

    # 3. Extract text
    paragraphs: list[str] = [
        p.get_text().strip()
        for p in soup.find_all(["p", "article"], limit=15)
        if len(p.get_text()) > 40
    ]
    full_text: str = "\n\n".join(paragraphs[:8])

    # 4. Images & GIFs
    raw_images, raw_gifs = extract_images_and_gifs(soup, html_content, url)
    final_images: list[str] = await fetch_images_optimized(raw_images, url, limit=15)

    # Validate GIFs (lighter check — just ensure they respond)
    final_gifs: list[str] = await fetch_images_optimized(raw_gifs, url, limit=10)

    # 5. Videos
    raw_videos: list[dict[str, str]] = []

    # Direct regex in HTML
    for v in re.findall(r"https?://[^\s\"'<>]+?\.(?:m3u8|mp4|mpd)", html_content):
        raw_videos.append({"title": "Direct Stream", "url": v})

    # <video>/<source> tags
    raw_videos.extend(extract_video_tags(soup, url))

    # iframes
    raw_videos.extend(extract_iframe_videos(soup, url))

    # JS patterns
    raw_videos.extend(extract_video_from_scripts(html_content, url))

    # 6. Deduplication
    final_videos: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_video_ids: set[str] = set()
    for v in raw_videos:
        v_url = v["url"]
        if v_url in seen_urls or "facebook.com" in v_url:
            continue
        vid_id: Optional[str] = None
        v_lower = v_url.lower()
        if any(x in v_lower for x in ["dood", "myvidplay"]):
            vid_match = re.search(r"/[ed]/([a-zA-Z0-9]+)", v_url)
            if vid_match:
                vid_id = vid_match.group(1)
                if vid_id in seen_video_ids:
                    continue
                seen_video_ids.add(vid_id)
        final_videos.append(v)
        seen_urls.add(v_url)

    logger.info(
        f"✅ [Engine V500] {'(JS Mode)' if used_js else '(Fast Mode)'} "
        f"-> {len(final_images)} Images | {len(final_gifs)} GIFs | {len(final_videos)} Videos"
    )

    return {
        "title": title,
        "text": full_text,
        "images": final_images,
        "gifs": final_gifs,
        "videos": final_videos[:15],
    }
