"""Job pipeline: video -> audio -> chunks -> transcription -> progressive SRT."""
from __future__ import annotations

import logging

from .audio import extract_audio, probe_duration, split_audio
from .engines.base import TranscriptionEngine
from .srt import Segment, from_srt, to_srt
from .store import Job, JobStatus

logger = logging.getLogger("subgen.pipeline")


async def process_job(
    job: Job,
    engine: TranscriptionEngine,
    chunk_seconds: float = 60.0,
    resume_from: int = 0,
) -> None:
    """Run the full pipeline for a job.

    The SRT file is rewritten after every chunk so a media player can pick up
    subtitles while the transcription is still running.
    If resume_from > 0, audio extraction is skipped (reuses existing wav) and
    the first resume_from chunks are skipped, loading the partial SRT instead.
    """
    try:
        workdir = job.video_path.parent / "work"
        wav_path = workdir / "audio.wav"

        job.status = JobStatus.EXTRACTING
        if resume_from > 0 and wav_path.exists():
            # Resuming: reuse the already-extracted wav.
            job.duration = await probe_duration(wav_path)
            wav = wav_path
        else:
            job.duration = await probe_duration(job.video_path)
            wav = await extract_audio(job.video_path, wav_path)

        chunks = await split_audio(wav, workdir / "chunks", chunk_seconds)
        job.chunks_total = len(chunks)

        # Load segments already written to the partial SRT.
        all_segments: list[Segment] = []
        if resume_from > 0 and job.srt_path.exists() and job.srt_path.stat().st_size > 0:
            all_segments = from_srt(job.srt_path.read_text(encoding="utf-8"))

        job.status = JobStatus.TRANSCRIBING
        job.chunks_done = resume_from
        job.progress = resume_from / max(len(chunks), 1)

        for chunk in chunks[resume_from:]:
            chunk_segments = await engine.transcribe_chunk(chunk.path, chunk.duration)
            all_segments.extend(s.shifted(chunk.offset) for s in chunk_segments)
            job.chunks_done = chunk.index + 1
            job.progress = job.chunks_done / max(job.chunks_total, 1)
            job.srt_path.write_text(to_srt(all_segments), encoding="utf-8")
            chunk.path.unlink(missing_ok=True)

        # Clean up any skipped chunks that split_audio re-created.
        for chunk in chunks[:resume_from]:
            chunk.path.unlink(missing_ok=True)

        job.srt_path.write_text(to_srt(all_segments), encoding="utf-8")
        wav.unlink(missing_ok=True)
        job.progress = 1.0
        job.status = JobStatus.DONE
    except Exception as exc:  # noqa: BLE001 - job errors are surfaced to the UI
        logger.exception("Job %s failed", job.id)
        job.status = JobStatus.FAILED
        job.error = str(exc)[:500]
