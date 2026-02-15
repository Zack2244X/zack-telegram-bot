"""
Deep Penetration Sniffer V15000
Intercepts video streams from web pages using browser network monitoring.
"""

import re
import asyncio
import random
import logging

from scraper.browser import get_browser_instance
from scraper.url_scoring import normalize_url

logger = logging.getLogger(__name__)

SNIFFER_LOCK = asyncio.Semaphore(1)


async def sniff_direct_video(url):
    """
    Deep Penetration Sniffer:
    1. Ignores HTML pages, only captures real video files (m3u8/mp4/ts)
    2. Enters iframes and clicks play buttons to reveal stream URLs
    3. Atomic Exit: stops immediately when high-score URL found
    4. Token Refresh: keeps freshest token for winning URL
    """
    best_candidate = None
    best_score = -9999
    cookies_str = ""
    seen_urls = {}

    stop_event = asyncio.Event()

    async with SNIFFER_LOCK:
        browser = await get_browser_instance()
        if not browser:
            return None, None

        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 720},
            ignore_https_errors=True,
            java_script_enabled=True,
            locale="en-US"
        )

        await context.route("**/*", lambda route:
            route.abort() if route.request.resource_type in ["font", "image", "stylesheet"]
            or any(bad in route.request.url.lower() for bad in [
                "tsyndicate", "googleads", "analytics", "pixel",
                "telemetry", "doubleclick", "popads", "adsterra",
                "syndication", "detyep.com"
            ])
            else route.continue_()
        )

        page = await context.new_page()

        async def process_candidate(r_url, content_type="", source="request"):
            nonlocal best_candidate, best_score, seen_urls
            try:
                if stop_event.is_set():
                    return
                if not r_url.startswith("http") or "blob:" in r_url:
                    return

                ct_lower = content_type.lower()
                if "text/html" in ct_lower or "application/xhtml" in ct_lower:
                    return
                if "embeds/?id=" in r_url or "embeds?id=" in r_url:
                    return

                r_url_lower = r_url.lower()

                skip_extensions = [
                    ".js", ".css", ".png", ".jpg", ".jpeg", ".svg",
                    ".gif", ".woff", ".woff2", ".ttf", ".ico", ".json", ".xml"
                ]
                url_path = r_url_lower.split('?')[0]
                if any(url_path.endswith(ext) for ext in skip_extensions):
                    return

                is_video_file = False
                video_score = 0

                # Extension-based detection
                if ".m3u8" in r_url_lower:
                    is_video_file = True
                    video_score = 500
                    if "master" in r_url_lower or "playlist" in r_url_lower:
                        video_score = 600
                elif ".mp4" in r_url_lower and "image" not in ct_lower:
                    is_video_file = True
                    video_score = 400
                elif ".ts" in r_url_lower and (
                    "segment" in r_url_lower or "seg" in r_url_lower
                    or re.search(r'\d+\.ts', r_url_lower)
                ):
                    is_video_file = True
                    video_score = 300
                elif ".m4s" in r_url_lower:
                    is_video_file = True
                    video_score = 300
                elif ".mpd" in r_url_lower:
                    is_video_file = True
                    video_score = 450
                elif ".webm" in r_url_lower:
                    is_video_file = True
                    video_score = 350

                # Content-type detection
                if "mpegurl" in ct_lower or "x-mpegurl" in ct_lower:
                    is_video_file = True
                    video_score = max(video_score, 550)
                elif "video/" in ct_lower:
                    is_video_file = True
                    video_score = max(video_score, 350)
                elif "dash+xml" in ct_lower or "mpd" in ct_lower:
                    is_video_file = True
                    video_score = max(video_score, 450)
                elif "octet-stream" in ct_lower and any(
                    x in r_url_lower for x in [".ts", ".m4s", "segment"]
                ):
                    is_video_file = True
                    video_score = max(video_score, 280)

                if not is_video_file:
                    return

                # Ad filtering
                ad_indicators = [
                    "ads", "advert", "banner", "tracker", "preview",
                    "trailer", "thumb", "poster", "popads", "prebid"
                ]
                if any(x in r_url_lower for x in ad_indicators):
                    return

                # Resolution bonus
                res_match = re.search(r'(240|360|480|720|1080|1440|2160)[pP]', r_url)
                if res_match:
                    video_score += int(res_match.group(1)) / 10

                if source == "response":
                    video_score += 15

                norm = normalize_url(r_url)
                seen_urls[norm] = r_url

                if video_score > best_score:
                    best_score = video_score
                    best_candidate = r_url
                    logger.info(f"🎯 REAL VIDEO Found: {r_url[:100]}... | Score: {video_score:.0f}")

                    if video_score >= 300:
                        logger.info(f"⚡ PERFECT HIT! Score: {video_score:.0f}. Stopping search.")
                        stop_event.set()

            except Exception as e:
                logger.debug(f"process_candidate error: {e}")

        page.on("request", lambda r: asyncio.create_task(
            process_candidate(r.url, source="request")
        ))
        page.on("response", lambda r: asyncio.create_task(
            process_candidate(r.url, r.headers.get("content-type", ""), source="response")
        ))

        try:
            logger.info(f"🛰️ Sniffer V15000 active. Deep scanning: {url[:60]}...")

            try:
                await page.goto(url, timeout=35000, wait_until="domcontentloaded")
            except Exception as e:
                logger.warning(f"⚠️ Page load issue (may be normal): {str(e)[:80]}")

            await asyncio.sleep(2)

            for i in range(40):
                if stop_event.is_set():
                    logger.info("⚡ Video captured! Exiting hunt loop.")
                    break

                # Click play buttons
                try:
                    play_selectors = [
                        '.play-btn', '.vjs-big-play-button',
                        '.plyr__control--overlaid', '#play-btn',
                        '.jw-icon-display', '.video-js', 'video',
                        'button[aria-label="Play"]', '.btn-play',
                        '#btn-watch', '.btn-watch', '[class*="play"]',
                    ]
                    for sel in play_selectors:
                        try:
                            loc = page.locator(sel).first
                            if await loc.count() > 0:
                                try:
                                    is_visible = await loc.is_visible(timeout=300)
                                except:
                                    is_visible = False
                                if is_visible:
                                    await loc.click(timeout=500)
                                    await asyncio.sleep(0.2)
                        except:
                            pass
                except:
                    pass

                # Explore iframes
                try:
                    for frame in page.frames:
                        if frame == page.main_frame:
                            continue
                        try:
                            frame_url = frame.url
                            if not frame_url or frame_url == "about:blank":
                                continue

                            if any(x in frame_url.lower() for x in [
                                'vidbom', 'uqload', 'vdoe', 'upstream',
                                'fembed', 'dood', 'myvidplay', 'vidoza',
                                'streamsb', 'mixdrop', 'streamtape'
                            ]):
                                logger.info(f"🎯 Found video server in frame: {frame_url[:60]}")

                            await frame.evaluate("""
                                () => {
                                    document.querySelectorAll('video, source').forEach(v => {
                                        if(v.tagName === 'VIDEO') {
                                            v.muted = true;
                                            v.play().catch(() => {});
                                        }
                                    });
                                    const selectors = [
                                        '.play-btn', '.vjs-big-play-button',
                                        '.plyr__control--overlaid',
                                        '[class*="play"]', 'button',
                                        '.jw-icon-display', '#play',
                                        '[data-plyr="play"]',
                                        '.btn', '.btn-play'
                                    ];
                                    selectors.forEach(s => {
                                        document.querySelectorAll(s).forEach(el => {
                                            try { el.click(); } catch(e) {}
                                        });
                                    });
                                }
                            """)

                            try:
                                inner_frames_data = await frame.evaluate("""
                                    () => {
                                        const iframes = document.querySelectorAll('iframe');
                                        return Array.from(iframes).map(f =>
                                            f.src || f.dataset.src || ''
                                        ).filter(u => u && u.startsWith('http'));
                                    }
                                """)
                                if inner_frames_data:
                                    for inner_url in inner_frames_data:
                                        logger.info(f"🔍 Found inner iframe: {inner_url[:60]}...")
                            except:
                                pass

                        except:
                            pass
                except:
                    pass

                # Random clicks
                if i % 3 == 0:
                    try:
                        x = random.randint(200, 800)
                        y = random.randint(200, 500)
                        await page.mouse.click(x, y)
                    except:
                        pass

                if i % 5 == 0 and i > 0:
                    try:
                        await page.keyboard.press("Space")
                    except:
                        pass

                if i > 30 and best_candidate:
                    logger.info(
                        f"⏱️ Grace timeout reached. Using best: "
                        f"{best_candidate[:60]}... | Score: {best_score:.0f}"
                    )
                    break

                await asyncio.sleep(0.5)

            if best_candidate:
                final_winner_url = seen_urls.get(
                    normalize_url(best_candidate), best_candidate
                )

                cookies_list = await context.cookies()
                cookies_str = "; ".join(
                    [f"{c['name']}={c['value']}" for c in cookies_list]
                )

                logger.info(
                    f"👑 VIDEO CAPTURED: {final_winner_url[:80]}... | Score: {best_score:.0f}"
                )
                return final_winner_url, cookies_str
            else:
                logger.warning("❌ No real video stream found in 20s search window.")
                return None, None

        except Exception as e:
            logger.error(f"❌ Sniffer V15000 Critical Error: {str(e)}")
            return None, None

        finally:
            if page:
                try:
                    await page.close()
                except:
                    pass
            if context:
                try:
                    await context.close()
                except:
                    pass

    return None, None
