"""Database operations for chat logs and user settings."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import aiosqlite

from config.settings import DB_PATH
from config.exceptions import DatabaseError

logger = logging.getLogger(__name__)

DB_SEMAPHORE: asyncio.Semaphore = asyncio.Semaphore(5)


async def init_db() -> None:
    """Initialize database tables."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS chat_log (
                user_id INTEGER,
                role TEXT,
                content TEXT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                personality_mode TEXT DEFAULT 'good'
            )
        """)
        await db.commit()


async def save_to_long_term(user_id: int, role: str, content: str) -> None:
    """Save a message to long-term storage."""
    try:
        async with DB_SEMAPHORE:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "INSERT INTO chat_log (user_id, role, content) VALUES (?, ?, ?)",
                    (user_id, role, content)
                )
                await db.commit()
    except Exception as e:
        logger.error(f"DB Write Error: {e}")


async def load_semantic_memory(
    user_id: int, query: str = "", limit: int = 5
) -> list[dict[str, str]]:
    """Load relevant past messages for context."""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            ignore_words = ["عايز", "ممكن", "شرح", "كيف", "مصر", "zack", "هل", "ما", "هو"]
            words = [w for w in query.split() if len(w) > 3 and w not in ignore_words]

            if not words:
                sql = "SELECT role, content FROM chat_log WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?"
                params: tuple = (user_id, limit)
            else:
                conditions = " OR ".join(["content LIKE ?" for _ in words])
                sql = f"""
                    SELECT role, content FROM chat_log
                    WHERE user_id = ? AND ({conditions})
                    ORDER BY timestamp DESC LIMIT ?
                """
                params = (user_id, *[f"%{w}%" for w in words], limit)

            cursor = await db.execute(sql, params)
            rows = await cursor.fetchall()
            return [{"role": r[0], "content": r[1]} for r in reversed(rows)]
    except Exception as e:
        logger.error(f"Semantic Recall Error: {e}")
        return []


async def set_user_mode(user_id: int, mode: str) -> None:
    """Change personality mode in database."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO user_settings (user_id, personality_mode)
            VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET personality_mode = ?
        """, (user_id, mode, mode))
        await db.commit()


async def get_user_mode(user_id: int) -> str:
    """Get user's personality mode from database."""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT personality_mode FROM user_settings WHERE user_id = ?",
                (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else 'normal'
    except Exception as e:
        logger.error(f"Error getting mode: {e}")
        return 'normal'
