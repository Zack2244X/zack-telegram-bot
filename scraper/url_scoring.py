"""URL scoring and confidence calculation for video detection."""

import re
import urllib.parse


def normalize_url(u):
    """Strip query parameters for URL comparison."""
    try:
        p = urllib.parse.urlparse(u)
        return f"{p.scheme}://{p.netloc}{p.path}".lower()
    except:
        return u.lower()


def calculate_confidence(url, content_type=""):
    """Calculate confidence score that URL is a real video."""
    conf = 0.0
    u = url.lower()
    ct = content_type.lower()

    if any(t in ct for t in ["mpegurl", "video/", "dash+xml"]):
        conf += 0.5
    if ".m3u8" in u:
        conf += 0.3
    if "master" in u or "playlist" in u:
        conf += 0.2
    if ".mp4" in u:
        conf += 0.1
    if any(x in u for x in ["preview", "ads", "trailer"]):
        conf -= 0.4

    return min(max(conf, 0.1), 1.0)


def score_url_advanced(url, content_type=""):
    """Advanced URL scoring for video detection with ad filtering."""
    u = url.lower()
    base_score = 0

    # Block embed HTML pages
    if "embeds/?id=" in u or "embeds?id=" in u:
        return -1000

    if re.match(r'https?://[^/]*dood[^/]*/e/', u):
        return 5

    forbidden_extensions = [
        ".js", ".css", ".png", ".jpg", ".jpeg", ".svg", ".gif",
        ".woff", ".woff2", ".ttf", ".ico", ".json"
    ]
    if any(u.split('?')[0].endswith(ext) for ext in forbidden_extensions):
        return -1000

    bad_domains = [
        "doubleclick", "syndication", "googleads", "analytics", "tsyndicate",
        "stat", "pixel", "telemetry", "tracking", "popads", "adsterra"
    ]
    if any(bad in u for bad in bad_domains):
        return -1000

    # Resolution detection
    res_match = re.search(r'(?:^|[^0-9])(240|360|480|720|1080|1440|2160)[pP](?:[^0-9]|$)', u) or \
                re.search(r'(\d{3,4})x(\d{3,4})', u)
    if res_match:
        try:
            if 'p' in res_match.group(0).lower():
                res_val = int(res_match.group(1))
            else:
                res_val = int(res_match.group(2))
            base_score += res_val / 10
        except:
            pass

    # Ad/prelander blocking
    if any(x in u for x in ["detyep.com", "prelanders", "player-pht", "index.htm"]):
        return -100

    # Media type scoring
    if any(x in u for x in [".m3u8", ".mp4", ".ts", ".m4s", "playlist"]):
        base_score += 200
    elif any(x in u for x in ["vidbom", "uqload", "vidoza", "upstream", "fembed"]):
        base_score += 80
    elif any(x in u for x in ["embed", "player", "vdo", "watch", "server"]):
        base_score += 35
    elif "dood" in u:
        base_score += 25

    # Confidence factor
    conf = calculate_confidence(url, content_type)
    final_score = base_score * (0.5 + conf)

    # Suspicious path check
    suspicious_paths = ["assets", "script", "webpack", "min.js"]
    if any(path in u for path in suspicious_paths):
        return -1000

    return final_score
