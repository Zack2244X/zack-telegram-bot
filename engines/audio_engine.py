"""Audio transcription engine using Whisper via Groq."""

import os
import re
import asyncio
import logging
import subprocess

from groq import Groq
from config.settings import API_KEYS, WHISPER_MODEL
from core.api_manager import KEY_LOCK
from utils.text import clean_transcription

# Arabic NLP for post-processing transcriptions
import pyarabic.araby as araby
try:
    from tashaphyne.normalize import normalize_searchtext
    _HAS_TASHAPHYNE_NORM = True
except ImportError:
    _HAS_TASHAPHYNE_NORM = False

logger = logging.getLogger(__name__)

transcription_sem = asyncio.Semaphore(2)
audio_sem = asyncio.Semaphore(3)


class AudioEngine:
    """Audio transcription with hallucination detection."""

    HALLUCINATION_PATTERNS = [
        r'اشترك\s*(وا|في|ب)\s*القناة',
        r'لا\s*تنس\s*(وا|ى)\s*ال(اشتراك|لايك)',
        r'فع\u0651?ل\s*(زر|زرار)\s*ال(لايك|اعجاب|جرس)',
        r'subscribe\s*(to)?\s*(the)?\s*channel',
        r'like\s*(and)?\s*subscribe',
        r'thanks\s*for\s*watching',
        r'شكرا\s*(على|لكم?|\s)\.?\s*الم(\s*شاهدة|تابعة)',
        r'السلام عليكم ورحمة الله وبركاته\.?$',
        r'^\s*\.\s*$',
        r'^\s*أعوذ بالله من الشيطان الرجيم\.?\s*$',
    ]

    @staticmethod
    def remove_hallucinations(text):
        """Remove known Whisper hallucination patterns."""
        if not text:
            return ""
        for pattern in AudioEngine.HALLUCINATION_PATTERNS:
            text = re.sub(pattern, '', text, flags=re.IGNORECASE)
        text = re.sub(r' {2,}', ' ', text)
        return text.strip()

    @staticmethod
    def normalize_arabic_transcription(text):
        """
        Post-process Arabic transcription using PyArabic:
        1. Fix common Whisper Arabic errors
        2. Normalize letter forms for consistency
        3. Fix spacing around Arabic punctuation
        """
        if not text:
            return ""

        # Strip any leftover diacritics that Whisper sometimes adds inconsistently
        text = araby.strip_tashkeel(text)
        # Strip tatweel (kashida) — Whisper sometimes hallucinates these
        text = araby.strip_tatweel(text)

        # Fix common Whisper Arabic hallucination patterns:
        # Whisper sometimes outputs "اللي" as "الذي" in Egyptian context and vice versa
        # We keep as-is since both are valid

        # Fix Arabic punctuation spacing
        text = re.sub(r'\s+([،؟؛:.])', r'\1', text)  # Remove space before Arabic punctuation
        text = re.sub(r'([،؟؛])\s*(?=\S)', r'\1 ', text)  # Ensure space after

        # Remove repeated words (common Whisper glitch in Arabic)
        text = re.sub(r'\b(\S+)\s+\1\b', r'\1', text)
        # Remove triple+ repeated words more aggressively
        text = re.sub(r'\b(\S+)(\s+\1){2,}\b', r'\1', text)

        # Fix common misrecognized words in Egyptian Arabic
        # Whisper sometimes outputs فصحى when speaker says عامية
        arabic_fixes = {
            'أنتَ': 'انت',
            'أنتِ': 'انتي',
            'هذا': 'هذا',  # keep as is
            'ماذا': 'ماذا',  # keep as is
        }
        # Only apply fixes if text is clearly Egyptian dialect
        egyptian_markers = ['يعني', 'كده', 'عشان', 'بتاع', 'ازاي', 'ليه']
        is_egyptian = any(m in text for m in egyptian_markers)
        if is_egyptian:
            for wrong, correct in arabic_fixes.items():
                text = text.replace(wrong, correct)

        # Collapse whitespace
        text = re.sub(r' {2,}', ' ', text)
        text = re.sub(r'\n{3,}', '\n\n', text)

        return text.strip()

    @staticmethod
    async def transcribe_file_direct(file_path, api_key, prev_text=""):
        """Send audio file directly to Whisper with context prompt."""
        try:
            with open(file_path, 'rb') as f:
                audio_data = f.read()

            file_name = os.path.basename(file_path)
            client_temp = Groq(api_key=api_key)

            base_prompt = "تفريغ صوتي باللهجة العربية. اكتب ما تسمعه بالضبط بدون إضافة أي كلام."
            if prev_text:
                last_words = ' '.join(prev_text.split()[-50:])
                whisper_prompt = f"{base_prompt} استمرار: {last_words}"
            else:
                whisper_prompt = base_prompt

            response = await asyncio.to_thread(
                client_temp.audio.transcriptions.create,
                file=(file_name, audio_data),
                model=WHISPER_MODEL,
                response_format="verbose_json",
                temperature=0.0,
                language="ar",
                prompt=whisper_prompt,
            )

            cleaned = AudioEngine.remove_hallucinations(response.text)
            cleaned = AudioEngine.normalize_arabic_transcription(cleaned)
            return cleaned
        except Exception as e:
            raise e


def ffmpeg_stream_split(input_file, output_dir, segment_time=60):
    """Split audio using FFmpeg with Opus encoding."""
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    output_pattern = os.path.join(output_dir, "part_%03d.ogg")
    cmd = [
        "ffmpeg",
        "-i", input_file,
        "-f", "segment",
        "-segment_time", str(segment_time),
        "-c:a", "libopus",
        "-b:a", "48k",
        "-ac", "1",
        "-ar", "16000",
        "-vbr", "on",
        "-application", "voip",
        "-reset_timestamps", "1",
        "-map", "0:a",
        "-y",
        output_pattern
    ]

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return sorted([
            os.path.join(output_dir, f) for f in os.listdir(output_dir)
            if f.startswith("part_") and f.endswith(".ogg")
        ])
    except subprocess.CalledProcessError as e:
        logger.error(f"FFmpeg Error: {e.stderr.decode()}")
        return []


async def safe_transcribe(file_path, prev_text=""):
    """Transcribe with automatic key rotation on failure."""
    import core.api_manager as api_mgr

    max_retries = len(API_KEYS) * 3
    async with transcription_sem:
        for _attempt in range(max_retries):
            async with KEY_LOCK:
                current_key = API_KEYS[api_mgr.current_key_index]

            try:
                text = await AudioEngine.transcribe_file_direct(
                    file_path, api_key=current_key, prev_text=prev_text
                )
                return clean_transcription(text)

            except Exception as e:
                error_msg = str(e).lower()
                if "401" in error_msg or "429" in error_msg or "invalid_api_key" in error_msg:
                    async with KEY_LOCK:
                        api_mgr.current_key_index = (api_mgr.current_key_index + 1) % len(API_KEYS)
                    logger.warning("⚠️ المفتاح بايظ، بجرب اللي بعده...")
                    continue
                elif "413" in error_msg:
                    logger.error(f"⚠️ القطعة {os.path.basename(file_path)} كبيرة أوي على الـ API")
                    return ""
                elif "timeout" in error_msg:
                    logger.warning(f"⏳ Timeout في القطعة {os.path.basename(file_path)}، بحاول تاني...")
                    await asyncio.sleep(3)
                    continue
                else:
                    logger.error(f"💥 خطأ غير معروف: {e}")
                    await asyncio.sleep(5)
                    continue

        logger.error(f"❌ فشل تفريغ القطعة {os.path.basename(file_path)} بعد {max_retries} محاولة.")
        return ""


async def safe_process_audio(file_path, api_key):
    """Process audio with semaphore rate limiting."""
    async with audio_sem:
        return await AudioEngine.transcribe_file_direct(file_path, api_key)
