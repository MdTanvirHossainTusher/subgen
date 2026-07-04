"""Google Gemini Flash transcription engine.

Sends each audio chunk inline to the Gemini generateContent endpoint and asks
for a strict-JSON list of timestamped segments. The free-tier Flash model
handles audio natively, so no separate speech API is needed.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path

import httpx

from ..srt import Segment

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent"
)

PROMPT = """You are a professional subtitle transcriber.
Transcribe the ENGLISH speech in this audio clip.

Return ONLY a JSON array, no markdown fences, no commentary. Each element:
{"start": <seconds from clip start, number>, "end": <seconds, number>, "text": "<spoken words>"}

Rules:
- Split into natural subtitle-sized phrases (max ~12 words each).
- start/end must be within 0 and the clip length and must not overlap.
- Skip music, silence and non-speech noise entirely.
- If there is no speech at all, return [].
"""


class GeminiError(RuntimeError):
    pass


def parse_gemini_segments(payload: dict, chunk_duration: float) -> list[Segment]:
    """Extract Segment list from a generateContent response payload."""
    try:
        parts = payload["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts)
    except (KeyError, IndexError) as exc:
        raise GeminiError(f"Unexpected Gemini response shape: {exc}") from exc

    # Be tolerant of models wrapping JSON in code fences.
    match = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if not match:
        return []
    try:
        raw = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise GeminiError(f"Gemini returned invalid JSON: {exc}") from exc

    segments: list[Segment] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = max(0.0, float(item["start"]))
            end = min(float(item["end"]), chunk_duration + 2.0)
            text_value = str(item.get("text", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if text_value and end > start:
            segments.append(Segment(start, end, text_value))
    return segments


class GeminiEngine:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        max_retries: int = 4,
        timeout: float = 120.0,
    ):
        if not api_key:
            raise GeminiError("A Gemini API key is required for the Gemini engine.")
        self.api_key = api_key
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        audio_b64 = base64.b64encode(audio_path.read_bytes()).decode()
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": PROMPT},
                        {
                            "inline_data": {
                                "mime_type": "audio/flac",
                                "data": audio_b64,
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        url = GEMINI_URL.format(model=self.model)

        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(self.max_retries):
                try:
                    resp = await client.post(
                        url,
                        params={"key": self.api_key},
                        json=body,
                    )
                    if resp.status_code == 429 or resp.status_code >= 500:
                        # Free tier rate limits: back off and retry.
                        raise GeminiError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                    resp.raise_for_status()
                    return parse_gemini_segments(resp.json(), chunk_duration)
                except (httpx.HTTPError, GeminiError) as exc:
                    last_error = exc
                    await asyncio.sleep(min(2 ** attempt * 2.0, 30.0))
        raise GeminiError(f"Gemini request failed after retries: {last_error}")
