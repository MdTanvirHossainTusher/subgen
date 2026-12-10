"""Gemini Transcribe (dedicated speech-to-text) through the Interactions API.

Each chunk is uploaded with the Files API, transcribed in verbatim mode with word-level
timestamps, then deleted. Words are grouped into subtitle-sized cues here.
"""
from __future__ import annotations

from pathlib import Path

import httpx

from ..srt import Segment
from .base import EngineError, check_response, with_retries

API = "https://generativelanguage.googleapis.com"
INTERACTIONS_URL = f"{API}/v1beta/interactions"
UPLOAD_URL = f"{API}/upload/v1beta/files"

MAX_CUE_CHARS = 84
MAX_CUE_SECONDS = 6.0
MAX_GAP_SECONDS = 0.8


def _seconds(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "0").strip().rstrip("s")
    try:
        return float(text)
    except ValueError:
        return 0.0


def _find_words(node) -> list[dict]:
    """Collect every word_info annotation, wherever the response nests it."""
    found: list[dict] = []
    if isinstance(node, dict):
        if node.get("type") == "word_info" and "text" in node:
            found.append(node)
        for value in node.values():
            found.extend(_find_words(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_find_words(value))
    return found


def _find_text(payload: dict) -> str:
    texts: list[str] = []
    for step in payload.get("steps", []) or []:
        for content in step.get("content", []) or []:
            if content.get("type") == "text" and content.get("text"):
                texts.append(content["text"])
    return " ".join(texts).strip() or str(payload.get("output_text", "")).strip()


def words_to_segments(words: list[dict], chunk_duration: float) -> list[Segment]:
    """Group timed words into cues: break on sentence ends, long pauses, length or duration."""
    segments: list[Segment] = []
    current: list[tuple[float, float, str]] = []

    def flush() -> None:
        if current:
            text = " ".join(w for _, _, w in current).strip()
            if text:
                segments.append(Segment(current[0][0], max(current[-1][1], current[0][0] + 0.3), text))
            current.clear()

    for word in words:
        text = str(word.get("text", "")).strip()
        if not text:
            continue
        start = max(0.0, _seconds(word.get("start_offset")))
        end = min(max(_seconds(word.get("end_offset")), start), chunk_duration + 2.0)
        if current:
            gap = start - current[-1][1]
            length = len(" ".join(w for _, _, w in current)) + 1 + len(text)
            if gap > MAX_GAP_SECONDS or length > MAX_CUE_CHARS or end - current[0][0] > MAX_CUE_SECONDS:
                flush()
        current.append((start, end, text))
        if text[-1] in ".?!":
            flush()
    flush()
    return segments


def parse_interaction(payload: dict, chunk_duration: float) -> list[Segment]:
    status = payload.get("status")
    if status and status not in ("completed", "COMPLETED"):
        raise EngineError(f"Gemini Transcribe returned status {status}")
    words = _find_words(payload)
    if words:
        return words_to_segments(words, chunk_duration)
    text = _find_text(payload)
    # No timings came back: one cue for the whole chunk is better than losing the speech.
    return [Segment(0.0, chunk_duration, text)] if text else []


class GeminiTranscribeEngine:
    name = "gemini_transcribe"

    def __init__(self, api_key: str, model: str = "gemini-transcribe-1", timeout: float = 300.0):
        if not api_key:
            raise EngineError("A Gemini API key is required.", permanent=True)
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def _upload(self, client: httpx.AsyncClient, audio_path: Path) -> tuple[str, str]:
        data = audio_path.read_bytes()
        start = await client.post(
            UPLOAD_URL,
            headers={
                "x-goog-api-key": self.api_key,
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(len(data)),
                "X-Goog-Upload-Header-Content-Type": "audio/flac",
            },
            json={"file": {"display_name": audio_path.name}},
        )
        check_response(start, "Gemini Files")
        upload_url = start.headers.get("x-goog-upload-url")
        if not upload_url:
            raise EngineError("Gemini Files API did not return an upload URL")
        done = await client.post(
            upload_url,
            headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
            content=data,
        )
        check_response(done, "Gemini Files")
        file = done.json().get("file", {})
        return file["uri"], file["name"]

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        async def call() -> list[Segment]:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                uri, name = await self._upload(client, audio_path)
                try:
                    resp = await client.post(
                        INTERACTIONS_URL,
                        headers={"x-goog-api-key": self.api_key},
                        json={
                            "model": self.model,
                            "input": [{"type": "audio", "uri": uri, "mime_type": "audio/flac"}],
                            "generation_config": {
                                "transcription_config": {
                                    "language_codes": [],
                                    "mode": {"type": "verbatim", "timestamp_granularities": ["word"]},
                                }
                            },
                        },
                    )
                    check_response(resp, "Gemini Transcribe")
                    return parse_interaction(resp.json(), chunk_duration)
                finally:
                    try:
                        await client.delete(f"{API}/v1beta/{name}", headers={"x-goog-api-key": self.api_key})
                    except httpx.HTTPError:
                        pass  # Files expire on their own after 48 hours.

        return await with_retries(call)
