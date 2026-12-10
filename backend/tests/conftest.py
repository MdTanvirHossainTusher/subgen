"""Test setup: every test gets a fresh database (built by the real Alembic migration) and storage.

Set TEST_DATABASE_URL to a PostgreSQL URL to run the suite against Postgres (CI does);
otherwise a SQLite file per test is used.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

BACKEND = Path(__file__).resolve().parents[1]
STRONG = "Str0ng!Passw0rd"


def _reset_caches() -> None:
    from app import catalog, settings, storage

    settings.get_settings.cache_clear()
    catalog.models.cache_clear()
    storage.reset_storage()


def _migrate(url: str) -> None:
    env = {**os.environ, "DATABASE_URL": url}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True,
                   capture_output=True)


@pytest.fixture(scope="session")
def template_db(tmp_path_factory) -> Path | None:
    if os.environ.get("TEST_DATABASE_URL"):
        return None
    path = tmp_path_factory.mktemp("db") / "template.db"
    _migrate(f"sqlite+aiosqlite:///{path.as_posix()}")
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch, template_db):
    pg = os.environ.get("TEST_DATABASE_URL")
    if pg:
        # Fresh schema per test, through the migration (down, then up).
        subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=BACKEND,
                       env={**os.environ, "DATABASE_URL": pg}, check=True, capture_output=True)
        _migrate(pg)
        url = pg
    else:
        db_path = tmp_path / "test.db"
        shutil.copy(template_db, db_path)
        url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PUBLIC_URL", "http://testserver")
    monkeypatch.setenv("SECRET_KEY", "test-secret-" + uuid.uuid4().hex)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch.setenv("STRIPE_PAYMENT_LINK", "https://buy.stripe.com/test_123")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("POSTGRES_HOST", "")
    monkeypatch.setenv("ADMIN_EMAIL", "")
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    _reset_caches()
    yield tmp_path
    _reset_caches()


@pytest.fixture()
async def client(env):
    from app import db
    from app.deps import auth_limiter, email_limiter, upload_limiter
    from app.main import create_app

    for limiter in (auth_limiter, email_limiter, upload_limiter):
        limiter.hits.clear()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver",
                                 headers={"X-Requested-With": "subgen"}) as c:
        yield c
    await db.dispose()


async def latest_token(email: str, topic: str) -> str:
    from app.db import sessionmaker
    from app.models import OutboxEvent

    async with sessionmaker()() as session:
        rows = (await session.execute(
            select(OutboxEvent).where(OutboxEvent.topic == topic).order_by(OutboxEvent.created_at.desc())
        )).scalars().all()
    for row in rows:
        if row.payload.get("email") == email:
            return row.payload["token"]
    raise AssertionError(f"no {topic} event for {email}")


async def signup(client: httpx.AsyncClient, email: str, verify: bool = True) -> dict:
    resp = await client.post("/api/auth/signup", json={"email": email, "password": STRONG, "name": "T"})
    assert resp.status_code == 201, resp.text
    if verify:
        token = await latest_token(email, "email.verify")
        resp = await client.post("/api/auth/verify-email", json={"token": token})
        assert resp.status_code == 200, resp.text
    return (await client.get("/api/auth/me")).json()


async def make_pro(user_id: str) -> None:
    from app.db import sessionmaker
    from app.models import User

    async with sessionmaker()() as session:
        user = await session.get(User, user_id)
        user.plan = "pro"
        user.subscription_status = "active"
        await session.commit()


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory) -> Path:
    """A 25-second test video with a tone audio track (needs ffmpeg)."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    path = tmp_path_factory.mktemp("media") / "sample.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc=size=160x120:rate=5:duration=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=25",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path),
    ], check=True)
    return path


@pytest.fixture(scope="session")
def silent_video(tmp_path_factory) -> Path:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    path = tmp_path_factory.mktemp("media") / "silent.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=5:duration=3",
        "-c:v", "libx264", "-preset", "ultrafast", str(path),
    ], check=True)
    return path
