"""Transcription jobs: upload one or many videos, follow progress, download the .srt."""
from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..catalog import KEY_HELP, ModelInfo, get_model, models
from ..db import get_session
from ..deps import client_ip, current_user, current_user_optional, upload_limiter, verified_user
from ..models import ACTIVE_STATUSES, Job, JobStatus, User, new_id, utcnow
from ..pricing import get_pricing
from ..security import encrypt_secret
from ..settings import get_settings
from ..storage import get_storage, safe_filename
from ..worker import hosted_minutes_used, server_key

router = APIRouter(prefix="/api", tags=["jobs"])

ALLOWED_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".mpg", ".mpeg", ".wmv", ".flv", ".ts",
    ".mts", ".m2ts", ".3gp", ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac",
}


def hosted_available(model: ModelInfo) -> bool:
    return model.hosted and (model.engine == "mock" or bool(server_key(model.provider)))


@router.get("/models")
async def list_models(user: User | None = Depends(current_user_optional)) -> dict:
    is_pro = bool(user and user.is_pro)
    s = get_settings()
    return {
        "models": [{**m.public(), "hosted_available": hosted_available(m),
                    "key_help": KEY_HELP.get(m.provider, "")} for m in models()],
        "can_use_hosted": is_pro,
        "default_hosted_model": s.default_hosted_model,
    }


def _spool(f: UploadFile, directory: Path) -> Path:
    f.file.seek(0)
    with tempfile.NamedTemporaryFile(delete=False, dir=directory, prefix=".upload-") as tmp:
        shutil.copyfileobj(f.file, tmp, length=1 << 20)
        return Path(tmp.name)


async def _active_count(session: AsyncSession, user_id: str) -> int:
    return int((await session.execute(select(func.count()).select_from(Job).where(
        Job.user_id == user_id, Job.status.in_(ACTIVE_STATUSES)))).scalar_one())


async def _resolve(session: AsyncSession, user: User, model_id: str, mode: str,
                   api_key: str | None) -> tuple[ModelInfo, bool, str | None]:
    """Validate a model choice. Returns (model, hosted, encrypted key)."""
    model = get_model(model_id)
    if model is None:
        raise HTTPException(status_code=400, detail=f"Unknown model '{model_id}'.")
    if mode == "hosted":
        if not user.is_pro:
            raise HTTPException(status_code=402, detail="Hosted models are part of SubGen Pro. "
                                                        "Subscribe, or use your own API key.")
        if not hosted_available(model):
            raise HTTPException(status_code=400, detail=f"{model.label} is not available as a hosted model.")
        used = await hosted_minutes_used(session, user.id)
        if used >= (await get_pricing(session)).pro_monthly_minutes:
            raise HTTPException(status_code=402, detail="You have used this month's Pro minutes. "
                                                        "Use your own API key until next month.")
        return model, True, None
    if mode != "own_key":
        raise HTTPException(status_code=400, detail="mode must be 'own_key' or 'hosted'.")
    if not model.byok:
        raise HTTPException(status_code=400, detail=f"{model.label} can't be used with your own key.")
    key = (api_key or "").strip()
    if model.engine != "mock" and not key:
        raise HTTPException(status_code=400, detail=f"Paste your {KEY_HELP.get(model.provider, 'API key')}.")
    if len(key) > 512:
        raise HTTPException(status_code=400, detail="That API key is too long.")
    return model, False, (encrypt_secret(key) if key else None)


@router.post("/jobs", status_code=201)
async def create_jobs(
    request: Request,
    files: list[UploadFile] = File(...),
    model: str = Form(...),
    mode: str = Form("own_key"),
    api_key: str | None = Form(None),
    chunk_seconds: float = Form(60.0),
    user: User = Depends(verified_user),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Create one job per uploaded file. The browser sends files in parallel requests."""
    s = get_settings()
    upload_limiter.check(client_ip(request))
    if not files:
        raise HTTPException(status_code=400, detail="Choose at least one file.")
    if len(files) > s.max_files_per_request:
        raise HTTPException(status_code=400, detail=f"Upload at most {s.max_files_per_request} files at once.")
    if not 10.0 <= chunk_seconds <= 300.0:
        raise HTTPException(status_code=400, detail="Chunk length must be between 10 and 300 seconds.")
    for f in files:
        if Path(safe_filename(f.filename or "")).suffix.lower() not in ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"{f.filename}: unsupported file type.")
        if f.size is not None and f.size > s.max_upload_bytes:
            raise HTTPException(status_code=413, detail=f"{f.filename} is larger than {s.max_upload_mb} MB.")
        if f.size == 0:
            raise HTTPException(status_code=400, detail=f"{f.filename} is empty.")
    limit = (await get_pricing(session)).max_active_jobs(user.is_pro)
    if await _active_count(session, user.id) + len(files) > limit:
        raise HTTPException(status_code=429, detail=f"You can have {limit} videos in progress at a time. "
                                                    "Wait for some to finish.")
    chosen, hosted, key_enc = await _resolve(session, user, model, mode, api_key)

    storage = get_storage()
    created: list[Job] = []
    try:
        for f in files:
            name = safe_filename(f.filename or "")
            job = Job(id=new_id(), user_id=user.id, filename=name, video_key="", srt_key="", model=chosen.id,
                      hosted=hosted, api_key_enc=key_enc, chunk_seconds=chunk_seconds, size_bytes=f.size or 0)
            job.video_key = f"{user.id}/{job.id}/{name}"
            job.srt_key = f"{user.id}/{job.id}/{Path(name).stem or 'subtitles'}.srt"
            # Move the spooled upload into storage (a rename on the same volume, or an S3 upload).
            s.data_dir.mkdir(parents=True, exist_ok=True)
            tmp_path = await asyncio.to_thread(_spool, f, s.data_dir)
            await storage.upload_from(tmp_path, job.video_key)
            job.size_bytes = storage.size(job.video_key)
            created.append(job)
            session.add(job)
        await session.commit()
    except BaseException:
        for job in created:
            storage.delete_prefix(f"{user.id}/{job.id}")
        raise
    return [j.public() for j in created]


async def _own_job(session: AsyncSession, user: User, job_id: str) -> Job:
    job = await session.get(Job, job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.get("/jobs")
async def list_jobs(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (await session.execute(
        select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(200))).scalars().all()
    return [j.public() for j in rows]


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, user: User = Depends(current_user),
                  session: AsyncSession = Depends(get_session)) -> dict:
    return (await _own_job(session, user, job_id)).public()


@router.get("/jobs/{job_id}/srt")
async def download_srt(job_id: str, user: User = Depends(current_user),
                       session: AsyncSession = Depends(get_session)):
    job = await _own_job(session, user, job_id)
    storage = get_storage()
    if not job.srt_ready or not storage.exists(job.srt_key):
        raise HTTPException(status_code=409, detail="No subtitles yet.")
    filename = Path(job.srt_key).name
    local = storage.local_path(job.srt_key)
    if local is not None:
        return FileResponse(local, media_type="application/x-subrip", filename=filename,
                            headers={"Cache-Control": "no-store"})
    return RedirectResponse(storage.presigned_get(job.srt_key, quote(filename)), status_code=307)


class RetryBody(BaseModel):
    model: str | None = None
    mode: str | None = None
    api_key: str | None = Field(default=None, max_length=512)


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, body: RetryBody, user: User = Depends(verified_user),
                    session: AsyncSession = Depends(get_session)) -> dict:
    job = await _own_job(session, user, job_id)
    if job.status not in (JobStatus.FAILED.value, JobStatus.CANCELED.value):
        raise HTTPException(status_code=409, detail="Only failed or canceled jobs can be retried.")
    if job.video_deleted or not get_storage().exists(job.video_key):
        raise HTTPException(status_code=410, detail="The video was already removed. Upload it again.")
    limit = (await get_pricing(session)).max_active_jobs(user.is_pro)
    if await _active_count(session, user.id) >= limit:
        raise HTTPException(status_code=429, detail=f"You can have {limit} videos in progress at a time.")
    model_id = body.model or job.model
    mode = body.mode or ("hosted" if job.hosted else "own_key")
    chosen, hosted, key_enc = await _resolve(session, user, model_id, mode, body.api_key)
    same_setup = chosen.id == job.model and hosted == job.hosted
    job.model, job.hosted, job.api_key_enc = chosen.id, hosted, key_enc
    job.status = JobStatus.QUEUED.value
    job.error = None
    job.attempts = 0
    job.available_at = utcnow()
    job.finished_at = None
    job.minutes_billed = 0.0
    if not same_setup:  # a different model starts over instead of mixing two transcripts
        job.chunks_done = 0
        job.progress = 0.0
        job.srt_ready = False
    await session.commit()
    return job.public()


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, user: User = Depends(current_user),
                     session: AsyncSession = Depends(get_session)) -> dict:
    job = await _own_job(session, user, job_id)
    if job.status not in ACTIVE_STATUSES:
        raise HTTPException(status_code=409, detail="This job is not running.")
    job.status = JobStatus.CANCELED.value
    job.error = "Canceled."
    job.api_key_enc = None
    job.finished_at = utcnow()
    await session.commit()
    return job.public()


@router.delete("/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str, user: User = Depends(current_user),
                     session: AsyncSession = Depends(get_session)) -> None:
    job = await _own_job(session, user, job_id)
    await session.delete(job)  # a running worker notices on its next save and stops
    await session.commit()
    get_storage().delete_prefix(f"{user.id}/{job.id}")
