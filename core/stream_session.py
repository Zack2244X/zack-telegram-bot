"""Stream Session Manager for video proxy service.

Generates unique SIDs and manages session lifecycle with TTL.
"""

from __future__ import annotations

import uuid
import time
import logging
from typing import Any, Optional

from config.settings import SESSION_TTL
from config.exceptions import SessionExpiredError

logger = logging.getLogger(__name__)

# Global session store
STREAM_SESSIONS: dict[str, dict[str, Any]] = {}


class StreamSessionManager:
    """Session engine for the video streaming proxy.

    - Generates unique SIDs per video extraction
    - Stores cookies/User-Agent securely away from the URL
    - Auto-cleans expired sessions to prevent RAM leaks
    """

    @staticmethod
    def create_session(data: dict[str, Any]) -> str:
        """Generate unique SID and store session data."""
        StreamSessionManager.cleanup()
        sid: str = str(uuid.uuid4())
        STREAM_SESSIONS[sid] = {
            "data": data,
            "timestamp": time.time(),
        }
        return sid

    @staticmethod
    def get_session_data(sid: str) -> Optional[dict[str, Any]]:
        """Retrieve session data by SID, checking TTL."""
        session = STREAM_SESSIONS.get(sid)
        if not session:
            return None

        if time.time() - session.get("timestamp", 0) > SESSION_TTL:
            STREAM_SESSIONS.pop(sid, None)
            logger.warning(f"⚠️ Session {sid[:8]} has expired and been removed.")
            return None

        return session.get("data")

    @staticmethod
    def cleanup() -> None:
        """Remove all expired sessions from memory."""
        now = time.time()
        expired_ids: list[str] = [
            sid
            for sid, sess in STREAM_SESSIONS.items()
            if now - sess.get("timestamp", 0) > SESSION_TTL
        ]
        for sid in expired_ids:
            STREAM_SESSIONS.pop(sid, None)
        if expired_ids:
            logger.info(
                f"🧹 GC Clean-up: Removed {len(expired_ids)} expired stream sessions from RAM."
            )
