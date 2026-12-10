"""Job model and metadata stores (in-memory for dev, DynamoDB for scale).

A ``Job`` no longer holds local filesystem paths — it holds storage *keys*
(``video_key`` / ``srt_key``) that mean the same thing whether the bytes live on
a local disk or in S3. Progress fields (status, progress, chunks_done, srt_ready)
are written back through ``store.save(job)`` after every step so that a separate
API process reading DynamoDB sees a worker's live progress.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol


class JobStatus(str, Enum):
    QUEUED = "queued"
    AWAITING_UPLOAD = "awaiting_upload"
    EXTRACTING = "extracting_audio"
    TRANSCRIBING = "transcribing"
    DONE = "done"
    FAILED = "failed"


@dataclass
class Job:
    id: str
    filename: str
    video_key: str
    srt_key: str
    engine: str
    chunk_seconds: float = 60.0
    status: JobStatus = JobStatus.QUEUED
    progress: float = 0.0          # 0..1
    duration: float = 0.0          # media duration in seconds
    chunks_total: int = 0
    chunks_done: int = 0
    srt_ready: bool = False
    error: str | None = None
    created_at: float = field(default_factory=time.time)

    def reset(self) -> None:
        self.status = JobStatus.QUEUED
        self.progress = 0.0
        self.duration = 0.0
        self.chunks_total = 0
        self.chunks_done = 0
        self.srt_ready = False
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
            "srt_ready": self.srt_ready,
        }


def _new_job(job_id: str, filename: str, engine: str, chunk_seconds: float) -> Job:
    stem = Path(filename).stem or "video"
    return Job(
        id=job_id,
        filename=filename,
        video_key=f"{job_id}/{filename}",
        srt_key=f"{job_id}/{stem}.srt",
        engine=engine,
        chunk_seconds=chunk_seconds,
    )


class JobStore(Protocol):
    def create(self, filename: str, engine: str, chunk_seconds: float = 60.0) -> Job: ...
    def get(self, job_id: str) -> Job | None: ...
    def all(self) -> list[Job]: ...
    def save(self, job: Job) -> None: ...
    def delete(self, job_id: str) -> bool: ...


class InMemoryJobStore:
    """Process-local dict. Fast and simple; single process, lost on restart.

    Stores metadata only; object cleanup on delete is done by the API layer
    through the Storage, uniformly for both backends.
    """

    def __init__(self, storage=None):
        self.jobs: dict[str, Job] = {}

    def create(self, filename: str, engine: str, chunk_seconds: float = 60.0) -> Job:
        job = _new_job(uuid.uuid4().hex[:12], filename, engine, chunk_seconds)
        self.jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def all(self) -> list[Job]:
        return sorted(self.jobs.values(), key=lambda j: j.created_at, reverse=True)

    def save(self, job: Job) -> None:
        self.jobs[job.id] = job

    def delete(self, job_id: str) -> bool:
        return self.jobs.pop(job_id, None) is not None


class DynamoJobStore:
    """Job records in a DynamoDB table keyed by ``id``.

    Shared across every stateless API replica and every worker, so any of them
    sees the same live job state. boto3 is imported lazily.

    ``all()`` uses a Scan, which is fine at hobby/mid scale. For very large job
    counts add a GSI on ``created_at`` and Query it instead.
    """

    def __init__(self, table_name: str):
        import boto3

        self.table = boto3.resource("dynamodb").Table(table_name)

    @staticmethod
    def _to_item(job: Job) -> dict:
        from decimal import Decimal

        item = asdict(job)
        item["status"] = job.status.value
        # DynamoDB rejects floats — store numbers as Decimal.
        for k in ("chunk_seconds", "progress", "duration", "created_at"):
            item[k] = Decimal(str(item[k]))
        return {k: v for k, v in item.items() if v is not None}

    @staticmethod
    def _from_item(item: dict) -> Job:
        return Job(
            id=item["id"],
            filename=item["filename"],
            video_key=item["video_key"],
            srt_key=item["srt_key"],
            engine=item["engine"],
            chunk_seconds=float(item.get("chunk_seconds", 60.0)),
            status=JobStatus(item.get("status", "queued")),
            progress=float(item.get("progress", 0.0)),
            duration=float(item.get("duration", 0.0)),
            chunks_total=int(item.get("chunks_total", 0)),
            chunks_done=int(item.get("chunks_done", 0)),
            srt_ready=bool(item.get("srt_ready", False)),
            error=item.get("error"),
            created_at=float(item.get("created_at", 0.0)),
        )

    def create(self, filename: str, engine: str, chunk_seconds: float = 60.0) -> Job:
        job = _new_job(uuid.uuid4().hex[:12], filename, engine, chunk_seconds)
        self.save(job)
        return job

    def get(self, job_id: str) -> Job | None:
        resp = self.table.get_item(Key={"id": job_id})
        item = resp.get("Item")
        return self._from_item(item) if item else None

    def all(self) -> list[Job]:
        items = self.table.scan().get("Items", [])
        jobs = [self._from_item(i) for i in items]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)

    def save(self, job: Job) -> None:
        self.table.put_item(Item=self._to_item(job))

    def delete(self, job_id: str) -> bool:
        existing = self.get(job_id)
        if not existing:
            return False
        self.table.delete_item(Key={"id": job_id})
        return True
