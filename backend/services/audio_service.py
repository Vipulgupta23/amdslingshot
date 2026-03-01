"""Groq Speech-to-Text service for audio transcription."""
import os
import logging
import tempfile
from pathlib import Path

logger = logging.getLogger("pactpilot.audio")


async def transcribe_audio(audio_bytes: bytes, filename: str) -> dict:
    """Transcribe audio using Groq STT API."""
    api_key = os.getenv("GROQ_API_KEY", "")
    model = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")

    if not api_key:
        logger.warning("GROQ_API_KEY not set, returning empty transcript")
        return {"text": "", "error": "GROQ_API_KEY not configured"}

    try:
        from groq import Groq

        client = Groq(api_key=api_key)

        # Write audio to temp file
        suffix = Path(filename).suffix or ".webm"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name

        with open(tmp_path, "rb") as audio_file:
            transcription = client.audio.transcriptions.create(
                model=model,
                file=audio_file,
                response_format="text",
            )

        os.unlink(tmp_path)

        text = transcription if isinstance(transcription, str) else str(transcription)
        logger.info(f"Transcribed audio: {text[:100]}...")
        return {"text": text.strip(), "error": None}

    except Exception as e:
        logger.error(f"Groq transcription failed: {e}")
        return {"text": "", "error": str(e)}
