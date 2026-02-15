"""Tests for config module."""

import sys
from pathlib import Path

# Ensure project root is in path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_base_dir_exists():
    """Verify BASE_DIR points to actual project directory."""
    from config.settings import BASE_DIR
    assert BASE_DIR.exists()
    assert (BASE_DIR / "config").is_dir()
    assert (BASE_DIR / "main.py").exists()


def test_api_keys_loaded():
    """Verify API keys are loaded from environment."""
    from config.settings import API_KEYS, BOT_TOKEN
    assert isinstance(API_KEYS, list)
    assert len(API_KEYS) > 0
    assert BOT_TOKEN and len(BOT_TOKEN) > 10


def test_encoding_initialized():
    """Verify tiktoken encoding is ready."""
    from config.settings import ENCODING
    tokens = ENCODING.encode("test message")
    assert isinstance(tokens, list)
    assert len(tokens) > 0


def test_download_dir_exists():
    """Verify downloads directory is created."""
    from config.settings import DOWNLOAD_DIR
    assert DOWNLOAD_DIR.exists()
    assert DOWNLOAD_DIR.is_dir()


def test_session_ttl_valid():
    """Session TTL should be a positive number."""
    from config.settings import SESSION_TTL
    assert SESSION_TTL > 0
    assert SESSION_TTL == 600
