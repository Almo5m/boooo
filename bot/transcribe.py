"""تفريغ الصوت لنص باستخدام Whisper على Groq."""
import logging
import os

import httpx

API_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MODEL = os.getenv("STT_MODEL") or "whisper-large-v3-turbo"


def is_configured() -> bool:
    return bool(os.getenv("GROQ_API_KEY"))


async def transcribe(audio: bytes, filename: str) -> str | None:
    """بترجع النص، أو None لو الخدمة فشلت."""
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                API_URL,
                headers={"Authorization": f"Bearer {os.getenv('GROQ_API_KEY', '')}"},
                data={"model": MODEL, "language": "ar"},
                files={"file": (filename, audio)},
            )
            response.raise_for_status()
            return response.json()["text"].strip()
    except (httpx.HTTPError, KeyError, ValueError) as error:
        logging.warning("transcription failed: %s", type(error).__name__)
        return None
