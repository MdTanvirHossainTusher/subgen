"""Gemini general models (generateContent with inline audio) returning timestamped JSON."""
from __future__ import annotations

import base64
from pathlib import Path

import httpx

from ..srt import Segment
from .base import PROMPT, EngineError, check_response, parse_segment_json, with_retries

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiError(EngineError):
    pass


def parse_gemini_segments(payload: dict, chunk_duration: float) -> list[Segment]:
    """Extract segments from a generateContent response payload."""
    try:
        candidate = payload["candidates"][0]
    except (KeyError, IndexError) as exc:
        feedback = payload.get("promptFeedback", {}).get("blockReason")
        if feedback:
            raise GeminiError(f"Gemini blocked the request: {feedback}", permanent=True) from exc
        raise GeminiError(f"Unexpected Gemini response shape: {exc}") from exc
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    return parse_segment_json(text, chunk_duration)


class GeminiEngine:
    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout: float = 180.0):
        if not api_key:
            raise GeminiError("A Gemini API key is required.", permanent=True)
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        body = {
            "contents": [{
                "parts": [
                    {"text": PROMPT},
                    {"inline_data": {"mime_type": "audio/flac",
                                     "data": base64.b64encode(audio_path.read_bytes()).decode()}},
                ]
            }],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }
        url = GEMINI_URL.format(model=self.model)

        async def call() -> list[Segment]:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, headers={"x-goog-api-key": self.api_key}, json=body)
                check_response(resp, "Gemini")
                return parse_gemini_segments(resp.json(), chunk_duration)

        return await with_retries(call)
