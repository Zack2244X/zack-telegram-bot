"""
Custom exception classes for Zack Bot.
Provides specific, descriptive errors instead of generic Exception.
"""

from typing import Any


class ZackBotError(Exception):
    """Base exception for all Zack Bot errors."""

    def __init__(self, message: str = "", details: Any = None) -> None:
        self.details = details
        super().__init__(message)


# ==========================================
# API & Authentication Errors
# ==========================================
class APIError(ZackBotError):
    """Base class for API-related errors."""
    pass


class APIKeyExhaustedError(APIError):
    """All API keys have been exhausted or are invalid."""
    pass


class APIRateLimitError(APIError):
    """API rate limit exceeded for current key."""

    def __init__(self, key_index: int, message: str = "") -> None:
        self.key_index = key_index
        super().__init__(message or f"Rate limit hit on key #{key_index + 1}")


class APIAuthenticationError(APIError):
    """API key is invalid or unauthorized."""

    def __init__(self, key_index: int, message: str = "") -> None:
        self.key_index = key_index
        super().__init__(message or f"Authentication failed for key #{key_index + 1}")


# ==========================================
# Media Extraction Errors
# ==========================================
class MediaExtractionError(ZackBotError):
    """Base class for media extraction failures."""
    pass


class VideoExtractionError(MediaExtractionError):
    """Failed to extract video from URL."""

    def __init__(self, url: str, reason: str = "") -> None:
        self.url = url
        super().__init__(f"Video extraction failed for {url[:60]}: {reason}")


class ImageExtractionError(MediaExtractionError):
    """Failed to extract images from URL."""
    pass


class SnifferTimeoutError(MediaExtractionError):
    """Sniffer timed out without finding video streams."""

    def __init__(self, url: str, duration: float = 0) -> None:
        self.url = url
        self.duration = duration
        super().__init__(f"Sniffer timeout after {duration:.1f}s on {url[:60]}")


# ==========================================
# Browser & Scraping Errors
# ==========================================
class BrowserError(ZackBotError):
    """Base class for browser/Playwright errors."""
    pass


class BrowserLaunchError(BrowserError):
    """Failed to launch or connect to browser instance."""
    pass


class PageLoadError(BrowserError):
    """Failed to load a web page."""

    def __init__(self, url: str, message: str = "") -> None:
        self.url = url
        super().__init__(message or f"Failed to load: {url[:60]}")


# ==========================================
# Transcription Errors
# ==========================================
class TranscriptionError(ZackBotError):
    """Base class for audio transcription failures."""
    pass


class AudioTooLargeError(TranscriptionError):
    """Audio file exceeds API size limit."""

    def __init__(self, filename: str, size_mb: float) -> None:
        self.filename = filename
        self.size_mb = size_mb
        super().__init__(f"File {filename} is too large ({size_mb:.1f}MB)")


class FFmpegError(TranscriptionError):
    """FFmpeg processing failed."""
    pass


# ==========================================
# Streaming & Proxy Errors
# ==========================================
class StreamError(ZackBotError):
    """Base class for streaming proxy errors."""
    pass


class SessionExpiredError(StreamError):
    """Stream session has expired (TTL exceeded)."""

    def __init__(self, sid: str) -> None:
        self.sid = sid
        super().__init__(f"Session {sid[:8]}... expired")


class UpstreamError(StreamError):
    """Failed to connect to upstream video server."""

    def __init__(self, url: str, status_code: int = 0) -> None:
        self.url = url
        self.status_code = status_code
        super().__init__(f"Upstream error {status_code} for {url[:60]}")


# ==========================================
# Database Errors
# ==========================================
class DatabaseError(ZackBotError):
    """Database operation failed."""
    pass
