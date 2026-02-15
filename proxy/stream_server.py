"""
Video Streaming Proxy Server.
Handles SID-based session routing, HLS manifest rewriting,
and binary stream forwarding with browser impersonation.
"""

import re
import asyncio
import logging
from urllib.parse import urlparse, urljoin

from aiohttp import web
from curl_cffi.requests import AsyncSession

from core.stream_session import StreamSessionManager
from scraper.video_resolver import get_stream_with_ytdlp
from utils.network import get_session

logger = logging.getLogger(__name__)

SEM = asyncio.Semaphore(5)


async def proxy_handler(request):
    """Main proxy request handler with SID routing."""
    # Clean SID from query
    sid = request.query.get('sid', '').strip()

    # Handle corrupted SIDs (VLC sometimes appends full URL)
    if 'http' in sid:
        sid_match = re.search(
            r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})', sid
        )
        if sid_match:
            sid = sid_match.group(1)
            logger.info(f"🔧 SID Cleaned from corrupted URL: {sid[:8]}...")
        else:
            logger.error(f"❌ Could not extract valid SID from: {sid[:50]}")
            return web.Response(text="Invalid Session ID", status=400)

    # Get session data
    session_data = StreamSessionManager.get_session_data(sid) if sid else None

    if not session_data:
        logger.warning(f"⚠️ Proxy Access Denied: SID {sid[:8] if sid else 'NONE'} invalid or expired.")
        return web.Response(
            text="❌ Session Expired. Please refresh the link.",
            status=410
        )

    # Extract session details
    target_url = session_data.get('url')
    target_cookie = session_data.get('cookie', '')
    target_ua = session_data.get('ua', '')
    target_referer = session_data.get('referer', 'https://egibest.show/')

    parsed_uri = urlparse(target_url)
    target_host = parsed_uri.netloc

    dynamic_referer = target_referer if target_referer else f"{parsed_uri.scheme}://{parsed_uri.netloc}/"

    # Build impersonation headers
    headers = {
        "Host": target_host,
        "User-Agent": target_ua if target_ua else (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
        "Referer": dynamic_referer,
        "Origin": (
            f"{urlparse(dynamic_referer).scheme}://{urlparse(dynamic_referer).netloc}"
            if dynamic_referer.startswith('http')
            else f"{parsed_uri.scheme}://{parsed_uri.netloc}"
        ),
        "Connection": "keep-alive",
        "Sec-Fetch-Dest": "video",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "cross-site",
        "Accept-Encoding": "identity;q=1, *;q=0",
    }

    if target_cookie:
        headers["Cookie"] = target_cookie

    # VLC Range support (seeking)
    vlc_range = request.headers.get('Range')
    if vlc_range:
        headers["Range"] = vlc_range
        logger.debug(f"📡 VLC Stream Request: {vlc_range}")

    async with SEM:
        try:
            # Smart Resolver: deep decrypt if needed
            is_direct = any(target_url.lower().endswith(x) for x in [".m3u8", ".mp4", ".ts", ".m4s"])
            is_ready_stream = any(x in target_url.lower() for x in ["dood", "myvid", "uqload"])

            if not is_direct and not is_ready_stream and any(
                x in target_url.lower() for x in ["embed", "watch"]
            ):
                logger.info(f"🔄 Resolver: Launching Deep Decryption for {target_host}...")
                real_url, real_cookies, real_ua = await get_stream_with_ytdlp(target_url)

                if real_url:
                    target_url = real_url
                    if real_cookies:
                        headers["Cookie"] = real_cookies
                    if real_ua:
                        headers["User-Agent"] = real_ua

                    parsed_real = urlparse(real_url)
                    headers.update({
                        "Host": parsed_real.netloc,
                        "Referer": f"{parsed_real.scheme}://{parsed_real.netloc}/",
                        "Origin": f"{parsed_real.scheme}://{parsed_real.netloc}",
                        "Sec-Fetch-Dest": "video"
                    })
                    logger.info(f"💎 Resolver Success: CDN -> {parsed_real.netloc}")

            # Upstream connection with browser impersonation
            async with AsyncSession(impersonate="chrome124", verify=False) as session:
                if request.headers.get("Range"):
                    headers["Range"] = request.headers.get("Range")

                max_upstream_retries = 3
                response = None
                for _retry in range(max_upstream_retries):
                    try:
                        response = await session.get(
                            target_url,
                            headers=headers,
                            allow_redirects=True,
                            stream=True,
                            timeout=40
                        )
                        if response.status_code == 503:
                            logger.warning(
                                f"⚠️ Server busy (503), retry {_retry+1}/{max_upstream_retries}..."
                            )
                            await asyncio.sleep(2 * (_retry + 1))
                            continue
                        break
                    except Exception as e:
                        if _retry < max_upstream_retries - 1:
                            logger.warning(f"⚠️ Upstream retry {_retry+1}: {e}")
                            await asyncio.sleep(2)
                            continue
                        logger.error(f"❌ Upstream Connection Failed: {e}")
                        return web.Response(text="Upstream Unreachable", status=502)

                if not response:
                    return web.Response(text="Upstream Unreachable", status=502)

                if response.status_code >= 400:
                    logger.error(f"❌ Server Error {response.status_code} | Target: {target_url[:50]}")
                    return web.Response(text="Source Error", status=response.status_code)

                content_type = response.headers.get("Content-Type", "").lower()
                is_hls = (
                    any(x in content_type for x in ["mpegurl", "x-mpegurl"])
                    or target_url.lower().endswith(".m3u8")
                )

                proxy_scheme = "http"
                proxy_host = request.host

                # Path A: HLS manifest rewriting
                if is_hls:
                    logger.info("🎞️ HLS Manifest Intercepted. Rewriting URIs via SID protocol...")
                    text_content = await response.atext()

                    new_lines = []
                    current_base = target_url.rsplit('/', 1)[0]

                    shared_session_data = {
                        "cookie": headers.get("Cookie", ""),
                        "ua": headers.get("User-Agent", ""),
                        "referer": headers.get("Referer", "")
                    }

                    for line in text_content.splitlines():
                        line = line.strip()

                        if not line:
                            new_lines.append(line)
                            continue

                        # Rewrite URI in EXT-X-KEY and EXT-X-MAP tags
                        if line.startswith("#EXT-X-KEY") or line.startswith("#EXT-X-MAP"):
                            uri_match = re.search(r'URI="([^"]+)"', line)
                            if uri_match:
                                original_uri = uri_match.group(1)
                                if not original_uri.startswith("http"):
                                    full_uri = urljoin(current_base + "/", original_uri)
                                else:
                                    full_uri = original_uri

                                key_session_data = shared_session_data.copy()
                                key_session_data["url"] = full_uri
                                key_sid = StreamSessionManager.create_session(key_session_data)
                                proxied_uri = f"{proxy_scheme}://{proxy_host}/stream?sid={key_sid}"
                                line = line.replace(original_uri, proxied_uri)

                            new_lines.append(line)
                            continue

                        # Regular HLS tags
                        if line.startswith("#"):
                            new_lines.append(line)
                            continue

                        # Segment URLs
                        if not line.startswith("http"):
                            full_seg_url = urljoin(current_base + "/", line)
                        else:
                            full_seg_url = line

                        seg_session_data = shared_session_data.copy()
                        seg_session_data["url"] = full_seg_url
                        new_sid = StreamSessionManager.create_session(seg_session_data)
                        new_lines.append(f"{proxy_scheme}://{proxy_host}/stream?sid={new_sid}")

                    return web.Response(
                        body="\n".join(new_lines).encode('utf-8'),
                        content_type="application/vnd.apple.mpegurl",
                        headers={
                            "Access-Control-Allow-Origin": "*",
                            "Cache-Control": "no-cache"
                        }
                    )

                # Path B: Binary video stream
                response_headers = {
                    "Content-Type": content_type if content_type else "video/mp4",
                    "Accept-Ranges": "bytes",
                    "Access-Control-Allow-Origin": "*"
                }

                if "Content-Length" in response.headers:
                    response_headers["Content-Length"] = response.headers["Content-Length"]
                if "Content-Range" in response.headers:
                    response_headers["Content-Range"] = response.headers["Content-Range"]

                proxy_response = web.StreamResponse(
                    status=response.status_code, headers=response_headers
                )
                await proxy_response.prepare(request)

                try:
                    async for chunk in response.aiter_content(chunk_size=64 * 1024):
                        if request.transport is None or request.transport.is_closing():
                            logger.debug("📡 VLC range request completed (normal behavior).")
                            break
                        await proxy_response.write(chunk)
                    await proxy_response.write_eof()
                except (ConnectionResetError, RuntimeError, asyncio.CancelledError):
                    logger.debug("📡 VLC stream chunk completed.")
                except Exception as e:
                    logger.debug(f"📡 Stream ended: {e}")

                return proxy_response

        except Exception as e:
            logger.error(f"❌ Proxy Failure: {str(e)}")
            return web.Response(text="Gateway Error", status=502)


def start_proxy_server():
    """Create and configure the proxy web application."""
    app = web.Application()
    app.router.add_get('/stream', proxy_handler)
    runner = web.AppRunner(app)
    return runner
