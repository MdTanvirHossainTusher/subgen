"""ffmpeg helpers: probe duration, extract audio, and split into chunks."""
from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass
from pathlib import Path


class FfmpegError(RuntimeError):
    pass


async def _run(*cmd: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise FfmpegError(err.decode(errors="replace")[-2000:])
    return out


async def probe_duration(path: Path) -> float:
    """Return media duration in seconds using ffprobe."""
    out = await _run(
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json", str(path),
    )
    data = json.loads(out)
    return float(data["format"]["duration"])


async def has_audio_stream(path: Path) -> bool:
    """True if the file contains at least one audio stream to transcribe."""
    out = await _run(
        "ffprobe", "-v", "error",
        "-select_streams", "a",
        "-show_entries", "stream=index",
        "-of", "json", str(path),
    )
    return bool(json.loads(out).get("streams"))


async def extract_audio(video: Path, out_wav: Path) -> Path:
    """Extract 16 kHz mono PCM audio — the cheapest format engines handle well."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    await _run(
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video),
        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(out_wav),
    )
    return out_wav


@dataclass
class Chunk:
    index: int
    path: Path
    offset: float  # seconds from start of the video
    duration: float


def plan_chunks(total_duration: float, chunk_seconds: float) -> list[tuple[float, float]]:
    """Return (offset, duration) pairs covering the full duration."""
    if total_duration <= 0:
        return []
    count = max(1, math.ceil(total_duration / chunk_seconds))
    plans: list[tuple[float, float]] = []
    for i in range(count):
        offset = i * chunk_seconds
        duration = min(chunk_seconds, total_duration - offset)
        if duration > 0.05:
            plans.append((offset, duration))
    return plans


async def split_audio(wav: Path, workdir: Path, chunk_seconds: float = 60.0) -> list[Chunk]:
    """Split audio into fixed-length chunks encoded as small FLAC files."""
    duration = await probe_duration(wav)
    workdir.mkdir(parents=True, exist_ok=True)
    chunks: list[Chunk] = []
    for i, (offset, dur) in enumerate(plan_chunks(duration, chunk_seconds)):
        out = workdir / f"chunk_{i:05d}.flac"
        await _run(
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{offset:.3f}", "-t", f"{dur:.3f}",
            "-i", str(wav),
            "-ac", "1", "-ar", "16000", "-c:a", "flac",
            str(out),
        )
        chunks.append(Chunk(index=i, path=out, offset=offset, duration=dur))
    return chunks
