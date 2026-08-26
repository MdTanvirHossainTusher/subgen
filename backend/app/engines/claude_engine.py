"""Anthropic Claude transcription engine.

Requires an Anthropic API key from console.anthropic.com.
Note: Claude Pro (claude.ai subscription) does NOT provide an API key —
you need a separate account with billing at console.anthropic.com.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path

import httpx

from ..srt import Segment

CLAUDE_URL = "https://api.anthropic.com/v1/messages"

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


class ClaudeError(RuntimeError):
    pass


def _parse_segments(text: str, chunk_duration: float) -> list[Segment]:
    match = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if not match:
        return []
    try:
        raw = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ClaudeError(f"Claude returned invalid JSON: {exc}") from exc
    segments: list[Segment] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = max(0.0, float(item["start"]))
            end = min(float(item["end"]), chunk_duration + 2.0)
            text_val = str(item.get("text", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if text_val and end > start:
            segments.append(Segment(start, end, text_val))
    return segments


class ClaudeEngine:
    name = "claude"

    def __init__(
        self,
        api_key: str,
        model: str = "claude-3-5-sonnet-20241022",
        max_retries: int = 3,
        timeout: float = 120.0,
    ):
        if not api_key:
            raise ClaudeError(
                "An Anthropic API key is required. Get one at console.anthropic.com "
                "(this is separate from a Claude Pro subscription)."
            )
        self.api_key = api_key
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        audio_b64 = base64.b64encode(audio_path.read_bytes()).decode()
        body = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {
                            "type": "document",
                            "source": {
                                "type": "base64",
                                "media_type": "audio/flac",
                                "data": audio_b64,
                            },
                        },
                    ],
                }
            ],
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(self.max_retries):
                try:
                    resp = await client.post(CLAUDE_URL, headers=headers, json=body)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        raise ClaudeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                    resp.raise_for_status()
                    data = resp.json()
                    text = "".join(
                        block.get("text", "")
                        for block in data.get("content", [])
                        if block.get("type") == "text"
                    )
                    return _parse_segments(text, chunk_duration)
                except (httpx.HTTPError, ClaudeError) as exc:
                    last_error = exc
                    await asyncio.sleep(min(2 ** attempt * 2.0, 30.0))
        raise ClaudeError(f"Claude request failed after retries: {last_error}")
