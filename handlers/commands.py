"""Bot command handlers: /start, /bad, /good, /normal."""

import logging
from telegram import Update
from telegram.ext import ContextTypes

from core.database import set_user_mode

logger = logging.getLogger(__name__)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command."""
    first_name = update.effective_user.first_name

    welcome_text = (
        f"يا مرحب يا وحش الكالي {first_name}! 🦁\n\n"
        "أنا **ZACK V80** المطور (SambaNova Edition)..\n"
        "⚡ المحرك الأساسي: DeepSeek V3.1 Terminus\n"
        "🛡️ وضع الاتصال: إنترنت مباشر (طلقة)\n"
        "🧠 محرك الطوارئ: GPT-OSS-120B\n\n"
        "ارمي سؤالك وسيب الباقي على المايسترو!"
    )

    await update.message.reply_text(welcome_text, parse_mode='Markdown')


async def set_mode_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /bad /good /normal personality mode commands."""
    user_id = update.effective_user.id
    command = update.message.text.strip().lower().lstrip('/')

    modes = {
        'bad': ("bad", "👹 خلاص يا دكر، من هنا ورايح الردح اشتغل.. ماحدش يلومني!"),
        'good': ("good", "😇 رجعنا للأصول يا هندسة. وضع المهندس المحترم قيد التشغيل."),
        'normal': ("normal", "🍃 تم تفعيل الوضع الطبيعي. توفير التوكنز في أقصى مستوياته!"),
    }

    if command in modes:
        mode, reply = modes[command]
        await set_user_mode(user_id, mode)
        await update.message.reply_text(reply)
