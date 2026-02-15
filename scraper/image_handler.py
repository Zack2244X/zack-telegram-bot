"""Image validation and parallel download handler."""

from __future__ import annotations

import asyncio
import logging
import urllib.parse
from typing import Optional

import httpx

from config.exceptions import ImageExtractionError

logger = logging.getLogger(__name__)

# Minimum bytes to consider an image valid (filters out tracking pixels / icons)
MIN_IMAGE_SIZE: int = 5_000

# Valid image content types
VALID_IMAGE_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
        "image/avif",
        "image/bmp",
        "image/tiff",
        "image/svg+xml",
    }
)


async def check_image_smart(
    client: httpx.AsyncClient, url: str, sem: asyncio.Semaphore
) -> Optional[str]:
    """Smart image check: HEAD first (size + content-type), then partial GET fallback."""
    async with sem:
        try:
            resp = await client.head(url, timeout=5)
            if resp.status_code == 200:
                content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                size = int(resp.headers.get("content-length", 0))

                # If content-type is available, validate it
                if content_type and content_type not in VALID_IMAGE_TYPES:
                    return None

                if size > MIN_IMAGE_SIZE:
                    return url

            # Fallback: partial GET
            async with client.stream("GET", url, timeout=5) as stream_resp:
                if stream_resp.status_code == 200:
                    ct = stream_resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if ct and ct not in VALID_IMAGE_TYPES:
                        return None
                    chunk = await stream_resp.aread(8192)
                    if len(chunk) > MIN_IMAGE_SIZE:
                        return url
        except Exception:
            pass
        return None


async def fetch_images_optimized(
    urls: list[str], base_url: str, limit: int = 15
) -> list[str]:
    """Parallel image download and validation manager."""
    if not urls:
        return []

    headers: dict[str, str] = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": base_url,
    }

    clean_urls: list[str] = []
    seen: set[str] = set()
    for u in urls:
        if not u.startswith("http"):
            u = urllib.parse.urljoin(base_url, u)
        if u not in seen:
            clean_urls.append(u)
            seen.add(u)

    sem = asyncio.Semaphore(10)

    async with httpx.AsyncClient(
        headers=headers, follow_redirects=True, verify=False
    ) as client:
        tasks = [check_image_smart(client, u, sem) for u in clean_urls[: limit * 2]]
        results = await asyncio.gather(*tasks)

    return [img for img in results if img][:limit]
