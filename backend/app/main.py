"""SubGen API — generate English SRT subtitles for any video.

Endpoints:
    GET    /api/health
    POST   /api/jobs            multipart: file, engine (gemini|mock), api_key?, chunk_seconds?
    GET    /api/jobs
    GET    /api/jobs/{id}
    GET    /api/jobs/{id}/srt   download (works mid-job: returns partial SRT)
    DELETE /api/jobs/{id}
"""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .engines.claude_engine import ClaudeEngine
from .engines.gemini import GeminiEngine
from .engines.mock import MockEngine
from .engines.whisper import WhisperEngine
from .pipeline import process_job
from .store import JobStore

DATA_DIR = Path(os.environ.get("SUBGEN_DATA_DIR", "/tmp/subgen-data"))
ALLOWED_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".mpg", ".mpeg",
    ".wmv", ".flv", ".ts", ".mp3", ".wav", ".m4a", ".flac", ".ogg",
}

app = FastAPI(title="SubGen", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
store = JobStore(DATA_DIR)


def build_engine(engine: str, api_key: str | None):
    if engine == "gemini":
        key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise HTTPException(status_code=400, detail="Gemini engine requires an API key.")
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        return GeminiEngine(api_key=key, model=model)
    if engine == "whisper":
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not key:
            raise HTTPException(status_code=400, detail="Whisper engine requires an OpenAI API key.")
        return WhisperEngine(api_key=key)
    if engine == "claude":
        key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise HTTPException(status_code=400, detail="Claude engine requires an Anthropic API key from console.anthropic.com.")
        model = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")
        return ClaudeEngine(api_key=key, model=model)
    if engine == "mock":
        return MockEngine()
    raise HTTPException(status_code=400, detail=f"Unknown engine '{engine}'.")


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True, "ffmpeg": shutil.which("ffmpeg") is not None}


@app.post("/api/jobs", status_code=201)
async def create_job(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    engine: str = Form("gemini"),
    api_key: str | None = Form(None),
    chunk_seconds: float = Form(60.0),
) -> dict:
    filename = Path(file.filename or "video.mp4").name
    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported file type.")
    if not 10.0 <= chunk_seconds <= 300.0:
        raise HTTPException(status_code=400, detail="chunk_seconds must be 10–300.")

    engine_impl = build_engine(engine, api_key)
    job = store.create(filename=filename, engine=engine, chunk_seconds=chunk_seconds)

    # Stream the upload to disk (movies can be several GB).
    with job.video_path.open("wb") as out:
        while chunk := await file.read(1 << 20):
            out.write(chunk)

    background.add_task(process_job, job, engine_impl, chunk_seconds)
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
async def download_srt(job_id: str) -> FileResponse:
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if not job.srt_path.exists() or job.srt_path.stat().st_size == 0:
        raise HTTPException(status_code=409, detail="No subtitles generated yet.")
    return FileResponse(
        job.srt_path,
        media_type="application/x-subrip",
        filename=job.srt_path.name,
    )


@app.post("/api/jobs/{job_id}/retry", status_code=200)
async def retry_job(
    job_id: str,
    background: BackgroundTasks,
    api_key: str | None = Form(None),
    engine: str | None = Form(None),
    force_restart: str | None = Form(None),
) -> dict:
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status not in ("failed",):
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried.")
    if not job.video_path.exists():
        raise HTTPException(status_code=410, detail="Original video file no longer exists.")
    if engine and engine != job.engine:
        job.engine = engine
    engine_impl = build_engine(job.engine, api_key)
    resume_from = 0 if force_restart else job.chunks_done
    job.reset()
    background.add_task(process_job, job, engine_impl, job.chunk_seconds, resume_from)
    return job.public()


@app.delete("/api/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str) -> None:
    if not store.delete(job_id):
        raise HTTPException(status_code=404, detail="Job not found.")


# `python -m app.main` convenience runner
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
