"""Voice generation engine using Groq TTS."""

import os
import re
import time
import wave
import random
import logging

from pydub import AudioSegment
from config.settings import BASE_DIR
from core.api_manager import execute_groq_api
from utils.text import smart_chunks

logger = logging.getLogger(__name__)


def split_audio_file(file_path, chunk_duration_sec=40):
    """Split audio file into chunks of given duration."""
    audio = AudioSegment.from_file(str(file_path))
    duration_ms = len(audio)
    chunk_ms = chunk_duration_sec * 1000
    parts = []
    for i in range(0, duration_ms, chunk_ms):
        chunk = audio[i:i + chunk_ms]
        part_path = file_path.parent / f"part_{i // chunk_ms}_{file_path.name}"
        chunk.export(str(part_path), format="wav")
        parts.append(part_path)
    return parts


async def generate_beast_voice(text):
    """Generate speech from text using Groq Orpheus Arabic model."""
    final_speech_path = BASE_DIR / "beast_voice.wav"
    try:
        # Clean text
        clean_text = re.sub(r'[*#`_~]', '', text)
        clean_text = re.sub(r'https?://\S+', '', clean_text)
        clean_text = re.sub(r'\{.*?\}|\[.*?\]', '', clean_text)
        clean_text = clean_text.strip()
        if not clean_text:
            return None

        chunks = smart_chunks(clean_text)
        temp_files = []
        logger.info(f"🎙️ جاري معالجة الصوت.. المايسترو شغال على {len(chunks)} مقطع.")

        for idx, chunk in enumerate(chunks):
            if not chunk.strip():
                continue

            chunk_file = BASE_DIR / f"temp_beast_{idx}_{int(time.time())}_{random.randint(1000, 9999)}.wav"

            try:
                response = await execute_groq_api(
                    request_type="audio",
                    model="canopylabs/orpheus-arabic-saudi",
                    voice="fahad",
                    response_format="wav",
                    input=chunk
                )
                response.write_to_file(chunk_file)
                temp_files.append(chunk_file)

            except Exception as e:
                logger.error(f"❌ فشل تحويل القطعة {idx}: {e}")

        if not temp_files:
            return None

        # Merge audio chunks
        data = []
        params = None
        for f in temp_files:
            try:
                with wave.open(str(f), 'rb') as w:
                    if params is None:
                        p = w.getparams()
                        params = (p.nchannels, p.sampwidth, p.framerate, 0, p.comptype, p.compname)
                    data.append(w.readframes(w.getnframes()))
                os.remove(f)
            except Exception as e:
                logger.error(f"Error reading/deleting temp file {f}: {e}")

        if data and params:
            try:
                with wave.open(str(final_speech_path), 'wb') as output:
                    output.setparams(params)
                    for frames in data:
                        output.writeframes(frames)
                return final_speech_path
            except Exception as e:
                logger.error(f"Wave Write Error: {e}")
                return None
        return None

    except Exception as e:
        logger.error(f"❌ خطأ عام في محرك الصوت: {e}")
        return None
