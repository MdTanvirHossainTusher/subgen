"""Mock engine: produces deterministic placeholder segments.

Used by the test suite and for trying the app without a Gemini API key.
"""
from __future__ import annotations

from pathlib import Path

from ..srt import Segment


class MockEngine:
    name = "mock"

    def __init__(self, phrase: str = "Demo subtitle", cue_seconds: float = 4.0):
        self.phrase = phrase
        self.cue_seconds = cue_seconds

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        segments: list[Segment] = []
        t = 0.0
        i = 1
        while t < chunk_duration:
            end = min(t + self.cue_seconds - 0.5, chunk_duration)
            segments.append(Segment(t, end, f"{self.phrase} {i}"))
            t += self.cue_seconds
            i += 1
        return segments
