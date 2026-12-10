"""Job pipeline: video -> audio -> chunks -> transcription -> progressive SRT.

Storage-agnostic: the source video and the output SRT are addressed by storage
*keys*, so the exact same code runs whether bytes live on a local disk (dev) or
in S3 (a worker in the scalable deployment). All intermediate audio (wav +
chunks) is created in a local temp dir and thrown away at the end.

Progress is flushed with ``store.save(job)`` after every step so that a separate
API process (reading DynamoDB) can watch a worker's live progress, and the SRT
is (re)written after every chunk so a player can pick up partial subtitles.
"""
from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path

from .audio import extract_audio, has_audio_stream, probe_duration, split_audio
from .engines.base import TranscriptionEngine
from .srt import Segment, from_srt, to_srt
from .storage import Storage
from .store import Job, JobStatus, JobStore

logger = logging.getLogger("subgen.pipeline")


async def process_job(
    job: Job,
    engine: TranscriptionEngine,
    storage: Storage,
    store: JobStore,
    chunk_seconds: float = 60.0,
    resume_from: int = 0,
) -> None:
    """Run the full pipeline for a job.

    If resume_from > 0, the first resume_from chunks are skipped and the partial
    SRT already in storage is loaded and extended.
    """
    workdir = Path(tempfile.mkdtemp(prefix=f"subgen-{job.id}-"))
    try:
        # Get the source video onto local disk for ffmpeg. Disk-backed storage
        # hands back the real path (no copy); S3 downloads it once.
        video = storage.local_path(job.video_key)
        if video is None:
            video = workdir / job.filename
            await storage.download_to(job.video_key, video)

        job.status = JobStatus.EXTRACTING
        store.save(job)

        job.duration = await probe_duration(video)
        if not await has_audio_stream(video):
            raise RuntimeError(
                f"{job.filename} has no audio track, so there is nothing to "
                "transcribe. Use a video/audio file that contains speech."
            )
        wav = await extract_audio(video, workdir / "audio.wav")
        chunks = await split_audio(wav, workdir / "chunks", chunk_seconds)
        job.chunks_total = len(chunks)

        # Resume: reload segments already written to the partial SRT.
        all_segments: list[Segment] = []
        if resume_from > 0 and storage.exists(job.srt_key) and storage.size(job.srt_key) > 0:
            all_segments = from_srt(await storage.get_text(job.srt_key))

        job.status = JobStatus.TRANSCRIBING
        job.chunks_done = resume_from
        job.progress = resume_from / max(len(chunks), 1)
        store.save(job)

        for chunk in chunks[resume_from:]:
            chunk_segments = await engine.transcribe_chunk(chunk.path, chunk.duration)
            all_segments.extend(s.shifted(chunk.offset) for s in chunk_segments)
            job.chunks_done = chunk.index + 1
            job.progress = job.chunks_done / max(job.chunks_total, 1)
            await storage.put_text(job.srt_key, to_srt(all_segments))
            job.srt_ready = True
            store.save(job)
            chunk.path.unlink(missing_ok=True)

        await storage.put_text(job.srt_key, to_srt(all_segments))
        job.srt_ready = True
        job.progress = 1.0
        job.status = JobStatus.DONE
        store.save(job)

        # The SRT is the deliverable; the source video is no longer needed.
        # Drop it now (keeps disk/S3 small) rather than waiting for a lifecycle
        # rule or an explicit delete. Best-effort: never fail a done job on this.
        try:
            storage.delete_key(job.video_key)
        except Exception:  # noqa: BLE001
            logger.warning("Could not delete source video for job %s", job.id)
    except Exception as exc:  # noqa: BLE001 - job errors are surfaced to the UI
        logger.exception("Job %s failed", job.id)
        job.status = JobStatus.FAILED
        job.error = str(exc)[:500]
        store.save(job)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
