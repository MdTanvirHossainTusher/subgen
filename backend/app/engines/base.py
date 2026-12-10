"""Transcription engine interface and shared helpers."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol, TypeVar

import httpx

from ..srt import Segment

T = TypeVar("T")

PROMPT = """You are a professional subtitle transcriber.
Transcribe the ENGLISH speech in this audio clip. If the speech is in another language,
translate it to natural English.

Return ONLY a JSON array, no markdown fences, no commentary. Each element:
{"start": <seconds from clip start, number>, "end": <seconds, number>, "text": "<spoken words>"}

Rules:
- Split into natural subtitle-sized phrases (max ~12 words each).
- start/end must be within 0 and the clip length and must not overlap.
- Skip music, silence and non-speech noise entirely.
- If there is no speech at all, return [].
"""


class EngineError(RuntimeError):
    """A transcription failure. `permanent` errors (bad key, bad model) are not retried."""

    def __init__(self, message: str, permanent: bool = False):
        super().__init__(message)
        self.permanent = permanent


class TranscriptionEngine(Protocol):
    name: str

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        """Transcribe one audio chunk. Times are relative to the chunk start."""
        ...


def _provider_message(resp: httpx.Response) -> str:
    """The human-readable message out of a Gemini/OpenAI error body, or a short text excerpt."""
    try:
        body = resp.json()
    except ValueError:
        return " ".join(resp.text.split())[:200]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict) and err.get("message"):
        return str(err["message"])[:300]
    if isinstance(err, str):
        return err[:300]
    return " ".join(resp.text.split())[:200]


def check_response(resp: httpx.Response, provider: str) -> None:
    """Raise a retryable EngineError for 429/5xx and a permanent one for other 4xx."""
    code = resp.status_code
    if code < 400:
        return
    message = _provider_message(resp)
    if code == 429:
        raise EngineError(f"{provider} rate limit or quota reached (HTTP 429): {message}")
    if code >= 500:
        raise EngineError(f"{provider} is having trouble (HTTP {code}): {message}")
    if code in (401, 403) or "api key" in message.lower():
        raise EngineError(f"{provider} rejected the API key. Check the key and retry. ({message})",
                          permanent=True)
    raise EngineError(f"{provider} refused the request (HTTP {code}): {message}", permanent=True)


async def with_retries(fn: Callable[[], Awaitable[T]], attempts: int = 5) -> T:
    """Exponential backoff (2, 4, 8, 16 s…) for rate limits and network errors."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return await fn()
        except EngineError as exc:
            if exc.permanent:
                raise
            last = exc
        except httpx.HTTPError as exc:
            last = exc
        if attempt < attempts - 1:
            await asyncio.sleep(min(2 ** (attempt + 1), 30))
    raise EngineError(f"Request failed after {attempts} attempts: {last}")


def parse_segment_json(text: str, chunk_duration: float) -> list[Segment]:
    """Parse the JSON array of {start, end, text} the prompt asks for. Tolerates code fences."""
    match = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if not match:
        return []
    try:
        raw = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise EngineError(f"Model returned invalid JSON: {exc}") from exc
    segments: list[Segment] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            start = max(0.0, float(item["start"]))
            end = min(float(item["end"]), chunk_duration + 2.0)
            value = str(item.get("text", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if value and end > start:
            segments.append(Segment(start, end, value))
    return segments
