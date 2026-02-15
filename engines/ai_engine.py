"""AI Engine: LLM integration for chat and text analysis."""

import logging

from config.settings import samba_client
from core.api_manager import execute_groq_api
from core.session_manager import session_manager
from core.database import get_user_mode

logger = logging.getLogger(__name__)


class AIEngine:
    """Text analysis engine (Direct Pass mode)."""

    @staticmethod
    async def analyze_text(text):
        """Direct pass-through mode for transcription results."""
        logger.info("⚡ تم استخدام وضع التمرير المباشر (Direct Pass) لتسريع المعالجة.")
        return {
            "detected_lang": "EGY",
            "full_content": text,
            "summary": "✅ تم التفريغ بنجاح! المحاضرة كاملة موجودة في ملف التكست المرفق بالأسفل.",
            "keywords": [],
            "sentiment_score": 5,
            "tone": "Neutral",
            "topics": []
        }


async def execute_gemini_api(messages):
    """
    Primary: SambaNova (Qwen3-235B)
    Fallback: Groq (openai/gpt-oss-120b)
    """
    user_msg = messages[-1]['content'].lower()
    coding_keywords = ["كود", "code", "خطأ", "error", "تحليل", "fix", "دالة", "function", "برمجة"]
    is_technical = any(word in user_msg for word in coding_keywords)
    token_limit = 4000 if is_technical else 800

    try:
        response = await samba_client.chat.completions.create(
            model="Qwen3-235B",
            messages=messages,
            max_tokens=token_limit,
            temperature=0.1,
            top_p=0.1
        )

        if response and response.choices[0].message.content:
            logger.info("✅ تم الرد بواسطة SambaNova")
            return response.choices[0].message.content

    except Exception as e:
        logger.error(f"🚨 SambaNova فشل: {e}")

        # Fallback: Groq GPT-OSS-120B
        logger.warning("🔄 جاري الانتقال للمنقذ الأخير: GPT-OSS-120B عبر Groq...")
        try:
            response_groq = await execute_groq_api(
                "chat",
                model="openai/gpt-oss-120b",
                messages=messages,
                max_completion_tokens=token_limit,
                temperature=1,
                top_p=1
            )

            if response_groq and response_groq.choices[0].message.content:
                logger.info("✅ تم الإنقاذ بنجاح بواسطة GPT-OSS-120B")
                return response_groq.choices[0].message.content

        except Exception as groq_err:
            logger.error(f"❌ حتى المنقذ الأخير فشل: {groq_err}")
            return "للأسف يا رجولة، السيرفرات (Samba & Groq) واقعة حالياً. جرب كمان شوية."

    return "عذراً، لم يتم توليد رد. تأكد من إعدادات الـ API."


async def get_beast_response(user_id, user_text, semantic_memory):
    """Generate AI response with personality modes (Economic Edition)."""
    try:
        current_mode = await get_user_mode(user_id)
    except Exception:
        current_mode = 'normal'

    messages = []
    system_prompt = ""

    if current_mode == 'good':
        system_prompt = "You are 'zack', a Senior Software Architect. Be concise and technical."
    elif current_mode == 'bad':
        system_prompt = "You are 'zack', a sharp-tongued Egyptian guy. Use funny banter."

    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
        logger.info(f"🎭 تم تفعيل مود الشخصية: {current_mode}")
    else:
        logger.info("🍃 يعمل الآن بالوضع العادي (Raw Mode) لتوفير التوكنز.")

    # Context management
    if current_mode == 'normal':
        current_history = session_manager.get_context(user_id)
        if current_history:
            messages.extend(current_history[-2:])
        logger.info(f"📉 [Economy Mode] Sending only last 2 messages for User {user_id}")
    else:
        if semantic_memory:
            messages.extend(semantic_memory[-2:])
        current_history = session_manager.get_context(user_id)
        if current_history:
            messages.extend(current_history[-5:])

    messages.append({"role": "user", "content": user_text})

    try:
        response_text = await execute_gemini_api(messages)
        return response_text
    except Exception as e:
        logger.error(f"❌ Error in get_beast_response: {e}")
        return "السيرفر مهنج يا وحش، جرب كمان شوية."
