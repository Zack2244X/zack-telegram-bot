"""
Zack Bot - Central Configuration
All constants, environment variables, and global clients.
"""

import os
import sys
import types
from pathlib import Path

from dotenv import load_dotenv

# ==========================================
# Base Directory & Environment
# ==========================================
BASE_DIR: Path = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

# ==========================================
# Logging Configuration (Centralized)
# ==========================================
from config.logging_config import setup_logging
setup_logging()

# ==========================================
# Python 3.13 Compatibility (audioop Monkey Patch)
# Must run before pydub is imported anywhere
# ==========================================
if "audioop" not in sys.modules:
    m = types.ModuleType("audioop")
    sys.modules["audioop"] = m
    m.add = lambda *args: args[0]
    m.mul = lambda *args: args[0]
    m.bias = lambda *args: args[0]
    m.tostring = lambda *args: args[0]
    m.getsample = lambda *args: 0
    m.lin2lin = lambda *args: args[0]
    m.ratecv = lambda *args: (args[0], None)
    m.avg = lambda *args: 0
    m.max = lambda *args: 0
    m.cross = lambda *args: 0
    m.tomono = lambda *args: args[0]
    m.getsampwidth = lambda *args: 2

# ==========================================
# Third-Party Imports (after monkey patch)
# ==========================================
import tiktoken
import httpx
from openai import AsyncOpenAI
from telethon import TelegramClient

# ==========================================
# Telegram & Telethon Configuration
# ==========================================
TELE_API_ID = int(os.environ['TELE_API_ID'])
TELE_API_HASH = os.environ['TELE_API_HASH']
BOT_TOKEN = os.environ['BOT_TOKEN']

tele_client = TelegramClient(
    str(BASE_DIR / 'zack_bot_session'),
    TELE_API_ID,
    TELE_API_HASH
)

# ==========================================
# AI API Configuration
# ==========================================
API_KEYS = os.environ['GROQ_API_KEYS'].split(',')
SAMBANOVA_API_KEY = os.environ['SAMBANOVA_API_KEY']

samba_client = AsyncOpenAI(
    api_key=SAMBANOVA_API_KEY,
    base_url="https://api.sambanova.ai/v1",
    http_client=httpx.AsyncClient(
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        timeout=httpx.Timeout(20.0, connect=5.0)
    )
)

# ==========================================
# Tokenizer
# ==========================================
ENCODING = tiktoken.get_encoding("cl100k_base")

# ==========================================
# Model Names
# ==========================================
WHISPER_MODEL = "whisper-large-v3"
LLAMA_MODEL = "llama-3.3-70b-versatile"

# ==========================================
# Paths
# ==========================================
DB_PATH = str(BASE_DIR / "beast_memory.db")
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(exist_ok=True)
FONT_PATH = str(BASE_DIR / "arial.ttf") if (BASE_DIR / "arial.ttf").exists() else None

# ==========================================
# Numeric Constants
# ==========================================
CHUNK_LENGTH_MS = 10 * 60 * 1000  # 10 minutes
WC_WIDTH = 800
WC_HEIGHT = 400
SESSION_TTL = 600  # 10 minutes for stream sessions
