"""OpenAI Whisper (`/v1/audio/transcriptions`, verbose_json with segment timestamps)."""
from __future__ import annotations

from pathlib import Path

import httpx

from ..srt import Segment
from .base import EngineError, check_response, with_retries

WHISPER_URL = "https://api.openai.com/v1/audio/transcriptions"


def parse_whisper(payload: dict, chunk_duration: float) -> list[Segment]:
    segments: list[Segment] = []
    for seg in payload.get("segments", []) or []:
        try:
            start = max(0.0, float(seg["start"]))
            end = min(float(seg["end"]), chunk_duration + 2.0)
        except (KeyError, TypeError, ValueError):
            continue
        text = str(seg.get("text", "")).strip()
        if text and end > start:
            segments.append(Segment(start, end, text))
    return segments


class WhisperEngine:
    name = "openai_whisper"

    def __init__(self, api_key: str, model: str = "whisper-1", timeout: float = 180.0):
        if not api_key:
            raise EngineError("An OpenAI API key is required.", permanent=True)
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        audio = audio_path.read_bytes()

        async def call() -> list[Segment]:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    WHISPER_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    data={"model": self.model, "response_format": "verbose_json",
                          "timestamp_granularities[]": "segment"},
                    files={"file": (audio_path.name, audio, "audio/flac")},
                )
                check_response(resp, "OpenAI")
                return parse_whisper(resp.json(), chunk_duration)

        return await with_retries(call)
