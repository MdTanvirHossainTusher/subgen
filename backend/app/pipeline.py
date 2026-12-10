"""Video -> audio -> chunks -> transcription (chunks in parallel) -> progressive SRT.

Database-free: the worker passes a `Progress` callback that persists state. The SRT is rewritten
after every chunk so a partial file can be downloaded while a long film is still running.
Resuming from chunk N keeps the cues that end before chunk N and re-does the rest.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from .audio import extract_audio, has_audio_stream, probe_duration, split_audio
from .engines.base import EngineError, TranscriptionEngine
from .srt import Segment, from_srt, to_srt
from .storage import Storage

logger = logging.getLogger("subgen.pipeline")


class PermanentJobError(RuntimeError):
    """The job cannot succeed by retrying (no audio, bad key, quota…)."""


@dataclass
class JobSpec:
    id: str
    filename: str
    video_key: str
    srt_key: str
    chunk_seconds: float
    resume_from: int = 0


@dataclass
class Update:
    status: str | None = None
    duration: float | None = None
    chunks_total: int | None = None
    chunks_done: int | None = None
    progress: float | None = None
    srt_ready: bool | None = None


Progress = Callable[[Update], Awaitable[None]]
DurationCheck = Callable[[float], Awaitable[None]]


async def process_job(
    spec: JobSpec,
    engine: TranscriptionEngine,
    storage: Storage,
    on_progress: Progress,
    check_duration: DurationCheck | None = None,
    chunk_concurrency: int = 3,
) -> float:
    """Run the pipeline; returns the media duration in seconds. Raises on failure."""
    workdir = Path(tempfile.mkdtemp(prefix=f"subgen-{spec.id}-"))
    try:
        video = storage.local_path(spec.video_key)
        if video is None:
            video = workdir / Path(spec.video_key).name
            await storage.download_to(spec.video_key, video)
        if not video.exists():
            raise PermanentJobError("The uploaded video is no longer available. Upload it again.")

        await on_progress(Update(status="extracting_audio"))
        try:
            duration = await probe_duration(video)
            audio_ok = await has_audio_stream(video)
        except Exception as exc:  # noqa: BLE001 - ffprobe could not read the file
            raise PermanentJobError(f"{spec.filename} is not a readable video or audio file.") from exc
        if not audio_ok:
            raise PermanentJobError(
                f"{spec.filename} has no audio track, so there is nothing to transcribe.")
        if check_duration:
            await check_duration(duration)

        wav = await extract_audio(video, workdir / "audio.wav")
        chunks = await split_audio(wav, workdir / "chunks", spec.chunk_seconds)
        wav.unlink(missing_ok=True)
        total = len(chunks)
        resume_from = min(max(spec.resume_from, 0), total)

        segments_by_chunk: dict[int, list[Segment]] = {}
        if resume_from and storage.exists(spec.srt_key):
            cutoff = resume_from * spec.chunk_seconds
            kept = [s for s in from_srt(await storage.get_text(spec.srt_key)) if s.end <= cutoff + 0.001]
            segments_by_chunk[-1] = kept

        done = set(range(resume_from))
        await on_progress(Update(status="transcribing", duration=duration, chunks_total=total,
                                 chunks_done=resume_from, progress=resume_from / max(total, 1)))

        lock = asyncio.Lock()
        sem = asyncio.Semaphore(max(1, chunk_concurrency))

        failed = asyncio.Event()

        async def run(chunk) -> None:
            async with sem:
                if failed.is_set():
                    return  # another chunk failed: don't start new work
                try:
                    found = await engine.transcribe_chunk(chunk.path, chunk.duration)
                except BaseException:
                    failed.set()
                    raise
            chunk.path.unlink(missing_ok=True)
            async with lock:
                segments_by_chunk[chunk.index] = [s.shifted(chunk.offset) for s in found]
                done.add(chunk.index)
                prefix = 0
                while prefix in done:
                    prefix += 1
                all_segments = [s for k in sorted(segments_by_chunk) for s in segments_by_chunk[k]]
                await storage.put_text(spec.srt_key, to_srt(all_segments))
                # chunks_done is the contiguous prefix: what a resume can safely skip.
                await on_progress(Update(chunks_done=prefix, progress=len(done) / max(total, 1),
                                         srt_ready=True))

        tasks = [asyncio.create_task(run(c)) for c in chunks[resume_from:]]
        try:
            # Let chunks already in flight finish and save, so a retry resumes after them.
            results = await asyncio.gather(*tasks, return_exceptions=True)
        except BaseException:  # the job itself was cancelled (shutdown)
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors:
            raise errors[0]

        all_segments = [s for k in sorted(segments_by_chunk) for s in segments_by_chunk[k]]
        await storage.put_text(spec.srt_key, to_srt(all_segments))
        await on_progress(Update(chunks_done=total, progress=1.0, srt_ready=True))
        return duration
    except EngineError as exc:
        if exc.permanent:
            raise PermanentJobError(str(exc)) from exc
        raise
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
