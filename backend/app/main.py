"""SubGen API — generate English SRT subtitles for any video.

Stateless: all job state lives in the configured store (in-memory or DynamoDB)
and all bytes in the configured storage (local disk or S3), so you can run many
copies of this app behind a load balancer. Work is handed to the configured
queue (inline asyncio, or SQS -> worker fleet). See app/config.py.

Endpoints:
    GET    /api/health
    POST   /api/jobs             multipart: file, engine, api_key?, chunk_seconds?
                                 (create + upload + start in one call)
    POST   /api/uploads          json: filename, engine, chunk_seconds?
                                 -> presigned upload URL (browser uploads direct)
    PUT    /api/jobs/{id}/blob    local-mode upload target for the presigned flow
    POST   /api/jobs/{id}/start   json: api_key? -> enqueue an uploaded job
    GET    /api/jobs
    GET    /api/jobs/{id}
    GET    /api/jobs/{id}/srt     download (works mid-job: returns partial SRT)
    POST   /api/jobs/{id}/retry
    DELETE /api/jobs/{id}
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse

from . import config
from .engines.factory import build_engine
from .store import JobStatus

ALLOWED_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".mpg", ".mpeg",
    ".wmv", ".flv", ".ts", ".mp3", ".wav", ".m4a", ".flac", ".ogg",
}

app = FastAPI(title="SubGen", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Wire up the backend (local or aws) once, at startup.
storage = config.get_storage()
store = config.get_store(storage)
queue = config.get_queue(storage, store)


def _validate_new(filename: str, engine: str, chunk_seconds: float) -> str:
    name = Path(filename or "video.mp4").name
    if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported file type.")
    if not 10.0 <= chunk_seconds <= 300.0:
        raise HTTPException(status_code=400, detail="chunk_seconds must be 10–300.")
    if engine not in {"gemini", "whisper", "claude", "mock"}:
        raise HTTPException(status_code=400, detail=f"Unknown engine '{engine}'.")
    return name


def _require_key(engine: str, api_key: str | None) -> None:
    """Fail fast with 400 if the chosen engine needs a key we don't have."""
    try:
        build_engine(engine, api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _enqueue(job, api_key: str | None, resume_from: int = 0) -> None:
    queue.enqueue({
        "job_id": job.id,
        "engine": job.engine,
        "api_key": api_key,
        "chunk_seconds": job.chunk_seconds,
        "resume_from": resume_from,
    })


@app.get("/api/health")
async def health() -> dict:
    import shutil

    return {
        "ok": True,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "backend": config.backend(),
    }


@app.post("/api/jobs", status_code=201)
async def create_job(
    request: Request,
    files: list[UploadFile] = File(...),
    engine: str = Form("gemini"),
    api_key: str | None = Form(None),
    chunk_seconds: float = Form(60.0),
) -> list[dict]:
    """Create + upload + start in one multipart call (simple client / tests)."""
    _require_key(engine, api_key)

    results = []
    for file in files:
        filename = _validate_new(file.filename or "video.mp4", engine, chunk_seconds)
        job = store.create(filename=filename, engine=engine, chunk_seconds=chunk_seconds)

        # Spool the upload to a temp file (movies can be several GB), then hand it to
        # storage — a local move, or an S3 upload.
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = Path(tmp.name)
                while chunk := await file.read(1 << 20):
                    tmp.write(chunk)
            await storage.upload_from(tmp_path, job.video_key)
        finally:
            if tmp_path and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        _enqueue(job, api_key)
        results.append(job.public())
    return results


@app.post("/api/uploads", status_code=201)
async def create_upload(payload: dict | list[dict] = Body(...)) -> dict | list[dict]:
    """Scalable path: create jobs and return presigned URLs to upload to.

    The browser PUTs the videos straight to storage (S3), so the bytes never pass
    through the API server. Call POST /api/jobs/{id}/start afterwards.
    """
    is_list = isinstance(payload, list)
    items = payload if is_list else [payload]
    results = []

    for item in items:
        filename = _validate_new(
            str(item.get("filename", "")),
            str(item.get("engine", "gemini")),
            float(item.get("chunk_seconds", 60.0)),
        )
        engine = str(item.get("engine", "gemini"))
        chunk_seconds = float(item.get("chunk_seconds", 60.0))

        job = store.create(filename=filename, engine=engine, chunk_seconds=chunk_seconds)
        job.status = JobStatus.AWAITING_UPLOAD
        store.save(job)

        content_type = str(item.get("content_type", "application/octet-stream"))
        presigned = storage.presigned_put(job.video_key, content_type)
        if presigned:
            upload = {"upload_url": presigned, "method": "PUT", "direct": True}
        else:
            # Local dev: no presigning — upload through our own PUT endpoint.
            upload = {"upload_url": f"/api/jobs/{job.id}/blob", "method": "PUT", "direct": False}
        results.append({**job.public(), **upload})
    
    return results if is_list else results[0]


@app.put("/api/jobs/{job_id}/blob", status_code=204)
async def upload_blob(job_id: str, request: Request) -> None:
    """Local-mode upload target for the presigned flow (S3 handles this itself)."""
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp_path = Path(tmp.name)
            async for chunk in request.stream():
                tmp.write(chunk)
        await storage.upload_from(tmp_path, job.video_key)
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@app.post("/api/jobs/{job_id}/start", status_code=200)
async def start_job(job_id: str, payload: dict = Body(default={})) -> dict:
    """Enqueue a job whose video has already been uploaded (presigned flow)."""
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if not storage.exists(job.video_key) or storage.size(job.video_key) == 0:
        raise HTTPException(status_code=409, detail="Video not uploaded yet.")
    api_key = payload.get("api_key")
    _require_key(job.engine, api_key)
    job.status = JobStatus.QUEUED
    store.save(job)
    _enqueue(job, api_key)
    return job.public()


@app.get("/api/jobs")
async def list_jobs() -> list[dict]:
    return [job.public() for job in store.all()]


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict:
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.public()


@app.get("/api/jobs/{job_id}/srt")
async def download_srt(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if not storage.exists(job.srt_key) or storage.size(job.srt_key) == 0:
        raise HTTPException(status_code=409, detail="No subtitles generated yet.")

    local = storage.local_path(job.srt_key)
    if local is not None:
        return FileResponse(
            local, media_type="application/x-subrip", filename=Path(job.srt_key).name
        )
    # S3: hand the browser a presigned download URL.
    url = storage.presigned_get(job.srt_key)
    return RedirectResponse(url, status_code=307)


@app.get("/api/srts")
async def list_srts() -> list[dict]:
    return await storage.list_srts()


@app.get("/api/srts/download")
async def download_srt_by_key(key: str):
    if not storage.exists(key):
        raise HTTPException(status_code=404, detail="SRT not found.")
    local = storage.local_path(key)
    if local is not None:
        return FileResponse(
            local, media_type="application/x-subrip", filename=Path(key).name
        )
    url = storage.presigned_get(key)
    return RedirectResponse(url, status_code=307)


@app.post("/api/jobs/{job_id}/retry", status_code=200)
async def retry_job(
    job_id: str,
    api_key: str | None = Form(None),
    engine: str | None = Form(None),
    force_restart: str | None = Form(None),
) -> dict:
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != JobStatus.FAILED:
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried.")
    if not storage.exists(job.video_key):
        raise HTTPException(status_code=410, detail="Original video file no longer exists.")
    if engine and engine != job.engine:
        job.engine = engine
    _require_key(job.engine, api_key)
    resume_from = 0 if force_restart else job.chunks_done
    job.reset()
    store.save(job)
    _enqueue(job, api_key, resume_from)
    return job.public()


@app.delete("/api/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str) -> None:
    if not store.delete(job_id):
        raise HTTPException(status_code=404, detail="Job not found.")
    storage.delete_prefix(job_id)


# `python -m app.main` convenience runner
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
