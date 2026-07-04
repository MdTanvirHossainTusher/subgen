"""Job model and a simple in-memory job store."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class JobStatus(str, Enum):
    QUEUED = "queued"
    EXTRACTING = "extracting_audio"
    TRANSCRIBING = "transcribing"
    DONE = "done"
    FAILED = "failed"


@dataclass
class Job:
    id: str
    filename: str
    video_path: Path
    srt_path: Path
    engine: str
    chunk_seconds: float = 60.0
    status: JobStatus = JobStatus.QUEUED
    progress: float = 0.0          # 0..1
    duration: float = 0.0          # media duration in seconds
    chunks_total: int = 0
    chunks_done: int = 0
    error: str | None = None
    created_at: float = field(default_factory=time.time)

    def reset(self) -> None:
        self.status = JobStatus.QUEUED
        self.progress = 0.0
        self.duration = 0.0
        self.chunks_total = 0
        self.chunks_done = 0
        self.error = None

    def public(self) -> dict:
        return {
            "id": self.id,
            "filename": self.filename,
            "engine": self.engine,
            "status": self.status.value,
            "progress": round(self.progress, 4),
            "duration": round(self.duration, 2),
            "chunks_total": self.chunks_total,
            "chunks_done": self.chunks_done,
            "error": self.error,
            "created_at": self.created_at,
            "srt_ready": self.srt_path.exists() and self.srt_path.stat().st_size > 0,
        }


class JobStore:
    def __init__(self, root: Path):
        self.root = root
        self.jobs: dict[str, Job] = {}
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, filename: str, engine: str, chunk_seconds: float = 60.0) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job_dir = self.root / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(filename).stem or "video"
        job = Job(
            id=job_id,
            filename=filename,
            video_path=job_dir / filename,
            srt_path=job_dir / f"{stem}.srt",
            engine=engine,
            chunk_seconds=chunk_seconds,
        )
        self.jobs[job_id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def all(self) -> list[Job]:
        return sorted(self.jobs.values(), key=lambda j: j.created_at, reverse=True)

    def delete(self, job_id: str) -> bool:
        job = self.jobs.pop(job_id, None)
        if not job:
            return False
        import shutil

        shutil.rmtree(self.root / job_id, ignore_errors=True)
        return True
