"""Playwright browser management and HTML rendering."""

import asyncio
import logging

from playwright.async_api import async_playwright

logger = logging.getLogger(__name__)

GLOBAL_PLAYWRIGHT = None
GLOBAL_BROWSER = None


async def get_browser_instance():
    """Singleton browser pattern with auto-recovery."""
    global GLOBAL_PLAYWRIGHT, GLOBAL_BROWSER

    try:
        if GLOBAL_BROWSER:
            if GLOBAL_BROWSER.is_connected():
                return GLOBAL_BROWSER
            else:
                logger.warning("⚠️ Browser lost connection. Cleaning up old instance...")
                try:
                    await GLOBAL_BROWSER.close()
                except:
                    pass
                GLOBAL_BROWSER = None

        if GLOBAL_PLAYWRIGHT is None:
            logger.info("🔧 Initializing Playwright Engine...")
            GLOBAL_PLAYWRIGHT = await async_playwright().start()

        logger.info("🔄 Starting Global Playwright Browser (Architect Mode)...")

        GLOBAL_BROWSER = await GLOBAL_PLAYWRIGHT.chromium.launch(
            headless=True,
            args=[
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-dev-shm-usage',
                '--disable-gpu',
                '--no-first-run',
                '--no-zygote',
                '--disable-extensions',
                '--disable-audio-output',
                '--mute-audio',
                '--disable-background-networking',
                '--disable-background-timer-throttling',
                '--disable-backgrounding-occluded-windows',
                '--disable-breakpad',
                '--disable-component-update',
                '--disable-domain-reliability',
                '--disable-hang-monitor',
                '--disable-ipc-flooding-protection',
                '--disable-notifications',
                '--disable-popup-blocking',
                '--disable-renderer-backgrounding',
                '--disable-sync',
                '--hide-scrollbars',
                '--metrics-recording-only',
                '--no-pings',
                '--password-store=basic',
                '--use-mock-keychain',
            ]
        )

        if GLOBAL_BROWSER and GLOBAL_BROWSER.is_connected():
            logger.info("✅ Global Browser is now Live and Optimized.")
            return GLOBAL_BROWSER
        else:
            raise Exception("Browser launched but not connected.")

    except Exception as e:
        logger.error(f"❌ Critical Error in Browser Instance Manager: {e}")
        GLOBAL_BROWSER = None
        return None


async def fetch_rendered_html_optimized(url, timeout=60000):
    """Render JS-heavy pages with Playwright (Survival Mode)."""
    context = None
    page = None
    try:
        browser = await get_browser_instance()
        if not browser:
            return ""

        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 720},
            ignore_https_errors=True,
            java_script_enabled=True
        )

        # Block heavy resources to speed up loading
        await context.route("**/*", lambda route:
            route.abort()
            if route.request.resource_type in ["image", "stylesheet", "font", "media", "other"]
            else route.continue_()
        )

        page = await context.new_page()

        try:
            await page.goto(url, timeout=timeout, wait_until="domcontentloaded")
        except Exception:
            logger.warning(f"⚠️ Timeout triggered for {url}, trying raw content extraction...")
            try:
                if page.url == "about:blank":
                    await page.goto(url, timeout=30000, wait_until="commit")
            except:
                pass

        # Handle Cloudflare challenges
        try:
            if "challenge" in page.url or "security" in await page.title():
                await asyncio.sleep(5)
        except:
            pass

        # Try clicking server buttons
        server_selectors = [
            '.server', 'li.server', '#watch-btn', '.btn-watch',
            'span:text("Vidbom")', 'span:text("Uqload")'
        ]
        for selector in server_selectors:
            try:
                if await page.locator(selector).first.is_visible():
                    await page.locator(selector).first.click(timeout=1000)
                    await asyncio.sleep(0.5)
            except:
                pass

        content = await page.content()

        # Merge iframe URLs
        for frame in page.frames:
            try:
                if "http" in frame.url and frame.url != "about:blank":
                    content += f' <iframe src="{frame.url}"></iframe> '
            except:
                pass

        return content

    except Exception as e:
        logger.error(f"Playwright V500 Error: {e}")
        return ""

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
