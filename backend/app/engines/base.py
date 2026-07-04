"""Transcription engine interface."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..srt import Segment


class TranscriptionEngine(Protocol):
    name: str

    async def transcribe_chunk(self, audio_path: Path, chunk_duration: float) -> list[Segment]:
        """Transcribe one audio chunk. Times are relative to the chunk start."""
        ...
