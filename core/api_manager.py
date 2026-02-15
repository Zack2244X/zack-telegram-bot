"""
API Key Rotation Manager for Groq.
Thread-safe key rotation with automatic failover.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from groq import Groq
from config.settings import API_KEYS
from config.exceptions import APIKeyExhaustedError, APIRateLimitError, APIAuthenticationError

logger = logging.getLogger(__name__)

current_key_index: int = 0
KEY_LOCK: asyncio.Lock = asyncio.Lock()


async def execute_groq_api(request_type: str, **kwargs: Any) -> Any:
    """
    Thread-safe API key rotation with automatic failover.
    
    Args:
        request_type: "chat" or "audio"
        **kwargs: Parameters passed to the Groq API call
        
    Returns:
        API response object
        
    Raises:
        APIKeyExhaustedError: All keys have been tried and failed
    """
    global current_key_index
    last_error: Exception | None = None

    for attempt in range(len(API_KEYS)):
        async with KEY_LOCK:
            current_api_key = API_KEYS[current_key_index]

        client = Groq(api_key=current_api_key)

        try:
            if request_type == "chat":
                response = await asyncio.to_thread(
                    client.chat.completions.create, **kwargs
                )
                return response
            elif request_type == "audio":
                response = await asyncio.to_thread(
                    client.audio.speech.create, **kwargs
                )
                return response
            else:
                raise ValueError(f"Unknown request_type: {request_type}")

        except Exception as e:
            last_error = e
            error_str = str(e).lower()
            if any(x in error_str for x in ["429", "rate limit", "401", "invalid_api_key"]):
                async with KEY_LOCK:
                    status = "محروق (401)" if "401" in error_str else "ليميت (429)"
                    logger.warning(
                        f"⚠️ المفتاح رقم {current_key_index + 1} طلع {status}.. بنقل على اللي بعده 🔄"
                    )
                    current_key_index = (current_key_index + 1) % len(API_KEYS)
                await asyncio.sleep(1)
                continue
            else:
                raise

    logger.error(f"❌ كل المفاتيح جربناها وكلها بايظة! آخر خطأ: {last_error}")
    raise APIKeyExhaustedError(f"All API keys exhausted. Last error: {last_error}")
