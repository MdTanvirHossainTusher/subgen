"""Turn a queue message into a running pipeline.

Used by both the inline (local) dispatcher and the SQS worker, so the two modes
share exactly one code path from "here is a job to do" to "run the pipeline".

A message is a plain dict:
    {"job_id", "engine", "api_key", "chunk_seconds", "resume_from"}
The user's API key rides in the message (never persisted in the job store) so
the worker can call the transcription API on the user's behalf.
"""
from __future__ import annotations

import logging

from .engines.factory import build_engine
from .pipeline import process_job
from .storage import Storage
from .store import JobStatus, JobStore

logger = logging.getLogger("subgen.runner")


async def run_job(msg: dict, storage: Storage, store: JobStore) -> None:
    job = store.get(msg["job_id"])
    if job is None:
        logger.warning("run_job: job %s not found", msg.get("job_id"))
        return
    try:
        engine = build_engine(msg["engine"], msg.get("api_key"))
    except ValueError as exc:
        job.status = JobStatus.FAILED
        job.error = str(exc)
        store.save(job)
        return
    await process_job(
        job,
        engine,
        storage,
        store,
        chunk_seconds=float(msg.get("chunk_seconds", 60.0)),
        resume_from=int(msg.get("resume_from", 0)),
    )
