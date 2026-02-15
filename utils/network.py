"""Network utilities: global HTTP session and IP detection."""

from __future__ import annotations

import socket
import logging
from typing import Optional

import aiohttp

logger = logging.getLogger(__name__)

GLOBAL_SESSION: Optional[aiohttp.ClientSession] = None


async def get_session() -> aiohttp.ClientSession:
    """Get or create the global aiohttp session."""
    global GLOBAL_SESSION
    if GLOBAL_SESSION is None or GLOBAL_SESSION.closed:
        connector = aiohttp.TCPConnector(
            limit=100, ttl_dns_cache=300, use_dns_cache=True
        )
        GLOBAL_SESSION = aiohttp.ClientSession(connector=connector)
    return GLOBAL_SESSION


def get_local_ip() -> str:
    """Detect machine's local IP for proxy server."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 1))
        ip = s.getsockname()[0]
    except Exception:
        ip = '127.0.0.1'
    finally:
        s.close()
    return ip
