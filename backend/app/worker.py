"""Worker: runs transcription jobs from the `jobs` table, relays the outbox, cleans up.

Scaling: each worker process runs WORKER_CONCURRENCY jobs at once, and any number of worker
processes (containers, servers) can share one database: jobs are claimed with
`FOR UPDATE SKIP LOCKED`, so no two workers ever take the same job. A worker keeps a lease on its
jobs (heartbeat); if it dies, the lease expires and another worker resumes the job from the last
finished chunk.

    python -m app.worker
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update

from . import outbox
from .catalog import get_model
from .db import sessionmaker
from .engines.base import EngineError
from .engines.factory import build_engine
from .models import ACTIVE_STATUSES, Job, JobStatus, User, utcnow
from .pipeline import JobSpec, PermanentJobError, Update, process_job
from .pricing import get_pricing
from .security import decrypt_secret
from .settings import get_settings
from .storage import get_storage

logger = logging.getLogger("subgen.worker")

WORKER_ID = f"{socket.gethostname()}-{os.getpid()}"


class JobGone(Exception):
    """The job was deleted or canceled while running."""


def month_start(now: datetime | None = None) -> datetime:
    now = now or utcnow()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def hosted_minutes_used(session, user_id: str, exclude_job: str | None = None) -> float:
    q = select(func.coalesce(func.sum(Job.minutes_billed), 0.0)).where(
        Job.user_id == user_id, Job.hosted.is_(True), Job.finished_at >= month_start())
    if exclude_job:
        q = q.where(Job.id != exclude_job)
    return float((await session.execute(q)).scalar_one())


def server_key(provider: str) -> str | None:
    s = get_settings()
    return {"gemini": s.gemini_api_key, "openai": s.openai_api_key}.get(provider) or None


async def claim_job() -> str | None:
    """Claim one due job (queued, or running with an expired lease). Returns its id."""
    s = get_settings()
    now = utcnow()
    async with sessionmaker()() as session:
        job = (await session.execute(
            select(Job)
            .where(or_(
                and_(Job.status == JobStatus.QUEUED.value, Job.available_at <= now),
                and_(Job.status.in_([JobStatus.EXTRACTING.value, JobStatus.TRANSCRIBING.value]),
                     Job.locked_until < now),
            ))
            .order_by(Job.available_at, Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )).scalars().first()
        if job is None:
            return None
        job.status = JobStatus.EXTRACTING.value
        job.locked_by = WORKER_ID
        job.locked_until = now + timedelta(seconds=s.job_lease_seconds)
        job.attempts += 1
        await session.commit()
        return job.id


async def _save(job_id: str, **values) -> None:
    """Update a job this worker still owns; raise JobGone if it was deleted or canceled."""
    async with sessionmaker()() as session:
        result = await session.execute(
            update(Job)
            .where(Job.id == job_id, Job.locked_by == WORKER_ID, Job.status.in_(ACTIVE_STATUSES))
            .values(**values, updated_at=utcnow())
        )
        await session.commit()
        if result.rowcount == 0:
            raise JobGone(job_id)


async def _finish(job_id: str, **values) -> None:
    async with sessionmaker()() as session:
        await session.execute(
            update(Job).where(Job.id == job_id, Job.locked_by == WORKER_ID)
            .values(**values, locked_by=None, locked_until=None, updated_at=utcnow()))
        await session.commit()


async def run_job(job_id: str) -> None:
    s = get_settings()
    storage = get_storage()
    async with sessionmaker()() as session:
        job = await session.get(Job, job_id)
        if job is None:
            return
        user = await session.get(User, job.user_id)
        spec = JobSpec(job.id, job.filename, job.video_key, job.srt_key, job.chunk_seconds,
                       resume_from=job.chunks_done)
        model = get_model(job.model)
        hosted, attempts, user_id = job.hosted, job.attempts, job.user_id
        key = server_key(model.provider) if (model and hosted) else decrypt_secret(job.api_key_enc)
        user_is_pro = bool(user and user.is_pro)

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(max(5, s.job_lease_seconds // 3))
            await _save(job_id, locked_until=utcnow() + timedelta(seconds=s.job_lease_seconds))

    async def on_progress(u: Update) -> None:
        values = {k: v for k, v in vars(u).items() if v is not None}
        await _save(job_id, **values)

    async def check_duration(duration: float) -> None:
        if not hosted:
            return
        async with sessionmaker()() as session:
            used = await hosted_minutes_used(session, user_id, exclude_job=job_id)
            quota = (await get_pricing(session)).pro_monthly_minutes
        if used + duration / 60 > quota:
            left = max(0, quota - used)
            raise PermanentJobError(
                f"This video is {duration / 60:.0f} min but only {left:.0f} min of your monthly Pro "
                "allowance is left. Use your own API key for it, or wait for next month.")

    beat = asyncio.create_task(heartbeat())
    try:
        if model is None:
            raise PermanentJobError(f"Model '{job.model}' is no longer offered. Retry with another model.")
        if hosted and not user_is_pro:
            raise PermanentJobError("Hosted models need an active Pro subscription.")
        if hosted and not key and model.engine != "mock":
            raise PermanentJobError("This hosted model is not configured on the server. Try another one.")
        engine = build_engine(model.id, key)
        duration = await process_job(spec, engine, storage, on_progress, check_duration, s.chunk_concurrency)
        await _finish(job_id, status=JobStatus.DONE.value, progress=1.0, error=None, api_key_enc=None,
                      finished_at=utcnow(), minutes_billed=(duration / 60) if hosted else 0.0)
        try:
            storage.delete_key(spec.video_key)
            await _finish(job_id, video_deleted=True)
        except Exception:  # noqa: BLE001 - cleanup job will retry
            logger.warning("Could not delete video of job %s", job_id)
        logger.info("Job %s done (%.0fs of media)", job_id, duration)
    except JobGone:
        logger.info("Job %s was deleted or canceled while running", job_id)
        async with sessionmaker()() as session:
            if await session.get(Job, job_id) is None:  # deleted: drop files written meanwhile
                storage.delete_prefix(f"{user_id}/{job_id}")
    except (PermanentJobError, EngineError) as exc:
        await _finish(job_id, status=JobStatus.FAILED.value, error=str(exc)[:1000], api_key_enc=None,
                      finished_at=utcnow())
        logger.info("Job %s failed: %s", job_id, exc)
    except asyncio.CancelledError:
        # Worker shutting down: hand the job back so another worker resumes it right away.
        await _finish(job_id, status=JobStatus.QUEUED.value, available_at=utcnow())
        raise
    except Exception as exc:  # noqa: BLE001 - transient: retry with backoff
        logger.exception("Job %s attempt %s failed", job_id, attempts)
        if attempts >= s.max_job_attempts:
            await _finish(job_id, status=JobStatus.FAILED.value, api_key_enc=None, finished_at=utcnow(),
                          error=f"Failed after {attempts} attempts: {str(exc)[:500]}")
        else:
            await _finish(job_id, status=JobStatus.QUEUED.value, error=f"Retrying: {str(exc)[:300]}",
                          available_at=utcnow() + timedelta(seconds=30 * 2 ** attempts))
    finally:
        beat.cancel()


async def cleanup_once() -> None:
    """Remove leftover source videos (failed/canceled jobs keep theirs for a retry window).

    Generated .srt files and job history are kept until the user deletes them.
    """
    s = get_settings()
    storage = get_storage()
    now = utcnow()
    async with sessionmaker()() as session:
        stale_videos = (await session.execute(
            select(Job).where(Job.video_deleted.is_(False),
                              Job.status.in_([JobStatus.DONE.value, JobStatus.FAILED.value, JobStatus.CANCELED.value]),
                              Job.updated_at < now - timedelta(hours=s.video_retention_hours)).limit(500)
        )).scalars().all()
        for job in stale_videos:
            try:
                storage.delete_key(job.video_key)
                job.video_deleted = True
                job.api_key_enc = None
            except Exception:  # noqa: BLE001
                logger.warning("cleanup: could not delete video of %s", job.id)
        await session.commit()
    await outbox.purge_processed()


class Worker:
    def __init__(self, concurrency: int | None = None):
        self.concurrency = concurrency or get_settings().worker_concurrency
        self.running: set[asyncio.Task] = set()
        self.stopping = asyncio.Event()

    async def _jobs_loop(self) -> None:
        while not self.stopping.is_set():
            claimed = False
            if len(self.running) < self.concurrency:
                try:
                    job_id = await claim_job()
                except Exception:  # noqa: BLE001 - database hiccup; try again shortly
                    logger.exception("claim failed")
                    job_id = None
                if job_id:
                    task = asyncio.create_task(run_job(job_id))
                    self.running.add(task)
                    task.add_done_callback(self.running.discard)
                    claimed = True
            if not claimed:
                try:
                    await asyncio.wait_for(self.stopping.wait(), timeout=1.0)
                except TimeoutError:
                    pass

    async def _periodic(self, fn, every: float) -> None:
        while not self.stopping.is_set():
            try:
                await fn()
            except Exception:  # noqa: BLE001
                logger.exception("%s failed", getattr(fn, "__name__", fn))
            try:
                await asyncio.wait_for(self.stopping.wait(), timeout=every)
            except TimeoutError:
                pass

    async def run(self, grace_seconds: float = 25.0) -> None:
        logger.info("Worker %s started (concurrency %s)", WORKER_ID, self.concurrency)
        loops = [
            asyncio.create_task(self._jobs_loop()),
            asyncio.create_task(self._periodic(outbox.relay_once, 2.0)),
            asyncio.create_task(self._periodic(cleanup_once, 600.0)),
        ]
        await self.stopping.wait()
        await asyncio.gather(*loops, return_exceptions=True)
        if self.running:
            logger.info("Waiting up to %ss for %s running job(s)", grace_seconds, len(self.running))
            _, pending = await asyncio.wait(self.running, timeout=grace_seconds)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        logger.info("Worker stopped")

    def stop(self) -> None:
        self.stopping.set()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    get_settings().validate_for_production()

    async def _main() -> None:
        worker = Worker()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, worker.stop)
            except NotImplementedError:  # Windows
                pass
        await worker.run()

    asyncio.run(_main())


if __name__ == "__main__":
    main()
