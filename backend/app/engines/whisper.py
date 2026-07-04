"""OpenAI Whisper transcription engine."""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from ..srt import Segment

WHISPER_URL = "https://api.openai.com/v1/audio/transcriptions"


class WhisperError(RuntimeError):
    pass


class WhisperEngine:
    name = "whisper"

    def __init__(self, api_key: str, model: str = "whisper-1", max_retries: int = 3, timeout: float = 120.0):
        if not api_key:
            raise WhisperError("An OpenAI API key is required. Get one at platform.openai.com.")
        self.api_key = api_key
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        audio_bytes = audio_path.read_bytes()
        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(self.max_retries):
                try:
                    resp = await client.post(
                        WHISPER_URL,
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        data={
                            "model": self.model,
                            "response_format": "verbose_json",
                            "timestamp_granularities[]": "segment",
                        },
                        files={"file": (audio_path.name, audio_bytes, "audio/flac")},
                    )
                    if resp.status_code == 429 or resp.status_code >= 500:
                        raise WhisperError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                    resp.raise_for_status()
                    segments: list[Segment] = []
                    for seg in resp.json().get("segments", []):
                        start = float(seg["start"])
                        end = min(float(seg["end"]), chunk_duration + 2.0)
                        text = str(seg.get("text", "")).strip()
                        if text and end > start:
                            segments.append(Segment(start, end, text))
                    return segments
                except (httpx.HTTPError, WhisperError) as exc:
                    last_error = exc
                    await asyncio.sleep(min(2 ** attempt * 2.0, 30.0))
        raise WhisperError(f"Whisper request failed after retries: {last_error}")
