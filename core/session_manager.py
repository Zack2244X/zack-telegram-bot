"""Chat session management with context trimming and summarization."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Optional

from config.settings import ENCODING
from core.database import save_to_long_term
from core.api_manager import execute_groq_api

logger = logging.getLogger(__name__)


async def ai_summarize_context(messages: list[dict[str, str]]) -> str:
    """Summarize conversation context using Llama-3.3-70B for speed."""
    try:
        if not messages:
            return ""

        text = "\n".join([f"{m['role']}: {m['content']}" for m in messages])
        summary_prompt = f"Summarize this Egyptian Arabic technical chat concisely, focus on facts:\n{text}"

        completion = await execute_groq_api(
            "chat",
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": summary_prompt}],
            max_completion_tokens=1024,
            temperature=1,
            top_p=1,
        )

        if completion and completion.choices[0].message.content:
            logger.info("📝 تم ضغط وتلخيص السياق بنجاح بواسطة Llama-3.3-70B")
            return completion.choices[0].message.content

        return "No summary generated."

    except Exception as e:
        logger.error(f"❌ خطأ في محرك التلخيص: {e}")
        return "Summary failed."


class SessionManager:
    """Manages per-user chat context with token trimming and summarization."""

    def __init__(self, max_tokens: int = 3500) -> None:
        self.short_term: dict[int, list[dict[str, str]]] = {}
        self.locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.max_tokens: int = max_tokens

    def count_tokens(self, text: Optional[str]) -> int:
        """Count tokens with null safety."""
        if text is None:
            return 0
        try:
            return len(ENCODING.encode(str(text)))
        except Exception as e:
            logger.error(f"⚠️ خطأ في حساب التوكنز: {e}")
            return 0

    async def add_message(self, user_id: int, role: str, content: str) -> None:
        """Add a message to short-term context and persist to database."""
        async with self.locks[user_id]:
            if user_id not in self.short_term:
                self.short_term[user_id] = []

            safe_content: str = content if content is not None else "⚠️ عذراً، لم يتم استلام رد من السيرفر."
            processed_content: str = safe_content[:2000] if role == "user" else safe_content

            self.short_term[user_id].append({"role": role, "content": processed_content})
            asyncio.create_task(save_to_long_term(user_id, role, processed_content))
            await self.trim(user_id)

    async def trim(self, user_id: int) -> None:
        """Trim and summarize conversation to save tokens."""
        messages = self.short_term[user_id]

        if len(messages) > 25:
            try:
                summary = await ai_summarize_context(messages[:-4])
                self.short_term[user_id] = [
                    {"role": "system", "content": f"Summary of previous chat: {summary}"}
                ] + messages[-4:]
                messages = self.short_term[user_id]
            except Exception as e:
                logger.error(f"❌ فشل تلخيص السياق: {e}")

        current_tokens: int = sum(self.count_tokens(m.get("content", "")) for m in messages)
        while current_tokens > self.max_tokens and len(messages) > 1:
            removed_msg = messages.pop(0)
            current_tokens -= self.count_tokens(removed_msg.get("content", ""))

    def get_context(self, user_id: int) -> list[dict[str, str]]:
        """Get current conversation context for a user."""
        return self.short_term.get(user_id, [])


# Global instance
session_manager: SessionManager = SessionManager()
