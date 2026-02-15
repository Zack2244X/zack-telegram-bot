"""Web search handler using local SearXNG instance."""

import logging
import httpx

logger = logging.getLogger(__name__)


async def search_web_for_beast(query):
    """Search using local SearXNG Docker instance."""
    url = "http://127.0.0.1:9999/search"
    is_video = any(
        w in query.lower()
        for w in ["يوتيوب", "youtube", "فيديو", "شرح", "مقاطع"]
    )
    category = "it" if any(
        x in query.lower() for x in ["python", "بايثون", "برمجة", "كود"]
    ) else "general"
    if is_video:
        category = "videos"

    params = {
        "q": query,
        "format": "json",
        "categories": category,
        "language": "ar-SA"
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as http_client:
            response = await http_client.get(url, params=params, headers=headers)
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                formatted_text = ""
                for r in results[:5]:
                    title = r.get("title", "نتيجة بحث")
                    link = r.get("url")
                    if link:
                        if not link.startswith("http"):
                            link = "https://" + link.lstrip("/")
                        icon = "🎥" if is_video or "youtube.com" in link else "🔹"
                        formatted_text += f"{icon} **{title}**\n🔗 {link}\n\n"
                if not formatted_text:
                    return "❌ السيرفر المحلي لم يجد روابط، جرب موضوع أوضح يا وحش.", None
                image_url = results[0].get("thumbnail") if results else None
                return formatted_text, image_url
            elif response.status_code == 403:
                return "⚠️ السيرفر المحلي (Docker) يرفض الطلب (403). تأكد من إعدادات settings.yml.", None
            else:
                return f"⚠️ خطأ من محرك البحث: {response.status_code}", None
    except Exception as e:
        print(f"DEBUG Local Search Error: {e}")
        return "⚠️ فشل الاتصال بمحرك البحث المحلي (SearXNG). تأكد من تشغيل الحاوية.", None
