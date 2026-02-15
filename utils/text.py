"""Text processing utilities."""

from __future__ import annotations

import re


def smart_chunks(text: str, limit: int = 1000) -> list[str]:
    """Split text into chunks at sentence boundaries."""
    chunks: list[str] = []
    while len(text) > limit:
        split_idx = text.rfind('.', 0, limit)
        if split_idx == -1:
            split_idx = text.rfind(' ', 0, limit)
        if split_idx == -1:
            split_idx = limit
        chunks.append(text[:split_idx].strip())
        text = text[split_idx:].strip()
    if text:
        chunks.append(text)
    return chunks


def clean_transcription(text: str | None) -> str:
    """Light text cleanup without altering original words."""
    if not text:
        return ""
    # Remove consecutive word repetitions (Whisper hallucination)
    text = re.sub(r'\b(\S+)( \1){2,}\b', r'\1', text)
    # Remove extra spaces
    text = re.sub(r' {2,}', ' ', text)
    # Remove excessive newlines
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()
