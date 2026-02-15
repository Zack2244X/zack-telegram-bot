"""Tests for utility modules."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.text import smart_chunks, clean_transcription
from utils.network import get_local_ip


class TestSmartChunks:
    """Tests for text chunking utility."""

    def test_short_text_no_split(self):
        result = smart_chunks("Hello world", limit=100)
        assert result == ["Hello world"]

    def test_splits_at_sentence_boundary(self):
        text = "First sentence. Second sentence. Third one."
        result = smart_chunks(text, limit=25)
        assert len(result) >= 2
        assert all(len(chunk) <= 25 or '.' not in chunk for chunk in result)

    def test_empty_text(self):
        result = smart_chunks("", limit=100)
        assert result == []

    def test_long_text_with_spaces(self):
        text = " ".join(["word"] * 200)
        result = smart_chunks(text, limit=50)
        assert all(len(chunk) <= 50 for chunk in result)


class TestCleanTranscription:
    """Tests for transcription cleanup."""

    def test_removes_word_repetitions(self):
        text = "hello hello hello hello world"
        result = clean_transcription(text)
        assert result.count("hello") < 4

    def test_removes_extra_spaces(self):
        text = "word1   word2    word3"
        result = clean_transcription(text)
        assert "  " not in result

    def test_removes_excessive_newlines(self):
        text = "line1\n\n\n\n\nline2"
        result = clean_transcription(text)
        assert "\n\n\n" not in result

    def test_empty_input(self):
        assert clean_transcription("") == ""
        assert clean_transcription(None) == ""


class TestNetworkUtils:
    """Tests for network utilities."""

    def test_get_local_ip_format(self):
        ip = get_local_ip()
        parts = ip.split(".")
        assert len(parts) == 4
        assert all(p.isdigit() for p in parts)

    def test_get_local_ip_not_empty(self):
        ip = get_local_ip()
        assert len(ip) >= 7  # minimum: "0.0.0.0"
