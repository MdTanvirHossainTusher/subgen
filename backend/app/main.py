"""SubGen API.

Stateless: users, sessions and jobs live in the database and files in storage, so several API
containers can run behind the proxy. Transcription runs in separate worker processes
(`python -m app.worker`); set EMBEDDED_WORKER=true to run one inside the API for local development.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from . import db
from .db import get_session
from .deps import CSRF_HEADER
from .pricing import get_pricing
from .routers import admin, auth, billing, jobs, oauth
from .settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("subgen.api")

# Cookie-authenticated writes must carry this header. Browsers can't add a custom header to a
# cross-site request without a CORS preflight, which we don't allow, so this blocks CSRF.
CSRF_EXEMPT = ("/api/billing/webhook",)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    s = get_settings()
    s.validate_for_production()
    worker_task = None
    worker = None
    if os.environ.get("EMBEDDED_WORKER", "").lower() in ("1", "true", "yes"):
        from .worker import Worker

        worker = Worker()
        worker_task = asyncio.create_task(worker.run(grace_seconds=5))
        logger.info("Embedded worker started (development mode)")
    yield
    if worker and worker_task:
        worker.stop()
        await worker_task
    await db.dispose()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="SubGen", version=s.app_version, lifespan=lifespan,
        docs_url=None if s.is_production else "/api/docs",
        redoc_url=None, openapi_url=None if s.is_production else "/api/openapi.json",
    )
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                           allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def csrf_and_headers(request: Request, call_next):
        if (request.method not in ("GET", "HEAD", "OPTIONS")
                and request.url.path.startswith("/api/")
                and not request.url.path.startswith(CSRF_EXEMPT)
                and request.headers.get(CSRF_HEADER) != "subgen"):
            return JSONResponse({"detail": "Missing X-Requested-With header."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # never leak a stack trace
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)

    @app.get("/api/health")
    async def health() -> dict:
        ok_db = True
        try:
            async with db.sessionmaker()() as session:
                await session.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            ok_db = False
        result = {"ok": ok_db, "database": ok_db, "ffmpeg": shutil.which("ffmpeg") is not None,
                  "version": s.app_version}
        return result if ok_db else JSONResponse(result, status_code=503)

    @app.get("/api/config")
    async def public_config(session: AsyncSession = Depends(get_session)) -> dict:
        """Everything the web app needs at runtime (so one image works for every deployment)."""
        p = await get_pricing(session)
        return {
            "version": s.app_version,
            "oauth_providers": oauth.enabled_providers(),
            "require_email_verification": s.require_email_verification,
            "billing_enabled": bool(p.stripe_payment_link),
            "pro_price_label": p.pro_price_label,
            "pro_monthly_minutes": p.pro_monthly_minutes,
            "free_max_active_jobs": p.free_max_active_jobs,
            "pro_max_active_jobs": p.pro_max_active_jobs,
            "max_upload_mb": s.max_upload_mb,
            "donate_url": s.donate_url,
            "author": {"name": s.author_name, "linkedin": s.author_linkedin_url,
                       "github": s.author_github_url, "website": s.author_website_url},
            "company": {"name": s.company_name, "url": s.company_url},
        }

    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(oauth.router)
    app.include_router(jobs.router)
    app.include_router(billing.router)
    return app


app = create_app()
