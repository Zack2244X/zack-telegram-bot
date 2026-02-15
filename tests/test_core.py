"""Tests for core modules."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.stream_session import StreamSessionManager, STREAM_SESSIONS
from scraper.url_scoring import normalize_url, calculate_confidence, score_url_advanced


class TestStreamSessionManager:
    """Tests for stream session lifecycle."""

    def test_create_session_returns_uuid(self):
        sid = StreamSessionManager.create_session({"url": "http://example.com/video.mp4"})
        assert len(sid) == 36  # UUID4 format
        assert sid.count("-") == 4

    def test_get_session_data_valid(self):
        data = {"url": "http://cdn.example.com/stream.m3u8", "cookie": "test=1"}
        sid = StreamSessionManager.create_session(data)
        result = StreamSessionManager.get_session_data(sid)
        assert result is not None
        assert result["url"] == data["url"]
        assert result["cookie"] == data["cookie"]

    def test_get_session_data_invalid_sid(self):
        result = StreamSessionManager.get_session_data("nonexistent-sid")
        assert result is None

    def test_cleanup_removes_expired(self):
        sid = StreamSessionManager.create_session({"url": "http://test.com"})
        # Force expire
        STREAM_SESSIONS[sid]["timestamp"] = time.time() - 9999
        StreamSessionManager.cleanup()
        assert sid not in STREAM_SESSIONS


class TestURLScoring:
    """Tests for URL scoring system."""

    def test_normalize_url_strips_query(self):
        url = "https://cdn.example.com/video/stream.m3u8?token=abc123&expire=999"
        result = normalize_url(url)
        assert "token" not in result
        assert "stream.m3u8" in result

    def test_m3u8_high_confidence(self):
        score = calculate_confidence("https://cdn.example.com/master.m3u8")
        assert score >= 0.5

    def test_ad_url_negative_score(self):
        score = score_url_advanced("https://doubleclick.net/ad/video.mp4")
        assert score < 0

    def test_video_url_positive_score(self):
        score = score_url_advanced("https://cdn.example.com/video/stream.m3u8")
        assert score > 100

    def test_js_file_blocked(self):
        score = score_url_advanced("https://example.com/player.min.js")
        assert score == -1000

    def test_resolution_bonus(self):
        score_720 = score_url_advanced("https://cdn.example.com/720p.mp4")
        score_360 = score_url_advanced("https://cdn.example.com/360p.mp4")
        assert score_720 > score_360


class TestExceptions:
    """Tests for custom exception hierarchy."""

    def test_base_exception(self):
        from config.exceptions import ZackBotError
        err = ZackBotError("test error", details={"code": 500})
        assert str(err) == "test error"
        assert err.details == {"code": 500}

    def test_api_rate_limit(self):
        from config.exceptions import APIRateLimitError
        err = APIRateLimitError(key_index=2)
        assert err.key_index == 2
        assert "3" in str(err)  # key_index + 1

    def test_video_extraction_error(self):
        from config.exceptions import VideoExtractionError
        err = VideoExtractionError("https://example.com/video", "timeout")
        assert "example.com" in str(err)
        assert err.url == "https://example.com/video"

    def test_exception_hierarchy(self):
        from config.exceptions import (
            ZackBotError, APIError, APIKeyExhaustedError,
            MediaExtractionError, VideoExtractionError,
            BrowserError, TranscriptionError, StreamError, DatabaseError
        )
        assert issubclass(APIError, ZackBotError)
        assert issubclass(APIKeyExhaustedError, APIError)
        assert issubclass(VideoExtractionError, MediaExtractionError)
        assert issubclass(MediaExtractionError, ZackBotError)
        assert issubclass(BrowserError, ZackBotError)
        assert issubclass(TranscriptionError, ZackBotError)
        assert issubclass(StreamError, ZackBotError)
        assert issubclass(DatabaseError, ZackBotError)
