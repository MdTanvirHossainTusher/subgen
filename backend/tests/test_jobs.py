"""Jobs end to end: multi-file upload -> worker (real ffmpeg, demo engine) -> .srt download."""
from __future__ import annotations

from app.models import Job
from tests.conftest import make_pro, signup


async def drain() -> None:
    """Run the worker until the queue is empty."""
    from app.worker import claim_job, run_job

    while job_id := await claim_job():
        await run_job(job_id)


def video_files(*paths):
    return [("files", (p.name if hasattr(p, "name") else "x.mp4", open(p, "rb"), "video/mp4")) for p in paths]


async def test_models_list(client):
    data = (await client.get("/api/models")).json()
    ids = [m["id"] for m in data["models"]]
    assert "gemini-4-hydrogen" in ids and "gemini-transcribe-1" in ids and "demo" in ids
    assert data["can_use_hosted"] is False


async def test_multiple_videos_end_to_end(client, sample_video, env):
    await signup(client, "jobs@example.com")
    resp = await client.post("/api/jobs", data={"model": "demo", "mode": "own_key", "chunk_seconds": "10"},
                             files=video_files(sample_video, sample_video, sample_video))
    assert resp.status_code == 201, resp.text
    jobs = resp.json()
    assert len(jobs) == 3 and all(j["status"] == "queued" for j in jobs)

    await drain()

    for job in jobs:
        done = (await client.get(f"/api/jobs/{job['id']}")).json()
        assert done["status"] == "done", done
        assert done["chunks_total"] == 3 and done["progress"] == 1.0
        srt = await client.get(f"/api/jobs/{job['id']}/srt")
        assert srt.status_code == 200
        assert "00:00:00,000 -->" in srt.text and "Demo subtitle" in srt.text
        assert 'filename="sample.srt"' in srt.headers["content-disposition"]
    # The source video is removed once the subtitles exist.
    assert not list((env / "data").rglob("sample.mp4"))


async def test_jobs_are_private(client, sample_video):
    await signup(client, "owner@example.com")
    job = (await client.post("/api/jobs", data={"model": "demo"}, files=video_files(sample_video))).json()[0]
    await client.post("/api/auth/logout")
    await signup(client, "intruder@example.com")
    assert (await client.get(f"/api/jobs/{job['id']}")).status_code == 404
    assert (await client.get(f"/api/jobs/{job['id']}/srt")).status_code == 404
    assert (await client.delete(f"/api/jobs/{job['id']}")).status_code == 404
    assert (await client.get("/api/jobs")).json() == []


async def test_upload_validation(client):
    await signup(client, "val@example.com")
    bad_ext = await client.post("/api/jobs", data={"model": "demo"}, files={"files": ("x.exe", b"MZ", "application/x-msdownload")})
    assert bad_ext.status_code == 400
    no_key = await client.post("/api/jobs", data={"model": "gemini-4-hydrogen"}, files={"files": ("a.mp4", b"x", "video/mp4")})
    assert no_key.status_code == 400 and "key" in no_key.json()["detail"].lower()
    unknown = await client.post("/api/jobs", data={"model": "gpt-99"}, files={"files": ("a.mp4", b"x", "video/mp4")})
    assert unknown.status_code == 400
    hosted = await client.post("/api/jobs", data={"model": "demo", "mode": "hosted"}, files={"files": ("a.mp4", b"x", "video/mp4")})
    assert hosted.status_code == 402
    hosted_gemini = await client.post("/api/jobs", data={"model": "gemini-4-hydrogen", "mode": "hosted"},
                                      files={"files": ("a.mp4", b"x", "video/mp4")})
    assert hosted_gemini.status_code == 402
    chunk = await client.post("/api/jobs", data={"model": "demo", "chunk_seconds": "5"}, files={"files": ("a.mp4", b"x", "video/mp4")})
    assert chunk.status_code == 400


async def test_active_job_limit(client):
    await signup(client, "limit@example.com")
    files = [("files", (f"v{i}.mp4", b"data", "video/mp4")) for i in range(4)]
    resp = await client.post("/api/jobs", data={"model": "demo"}, files=files)
    assert resp.status_code == 429


async def test_api_key_is_encrypted_and_wiped(client, sample_video, monkeypatch):
    from app.db import sessionmaker
    from app.engines import factory
    from app.engines.mock import MockEngine

    seen = {}

    def fake_build(model_id, api_key):
        seen["key"] = api_key
        return MockEngine()

    monkeypatch.setattr("app.worker.build_engine", fake_build)
    await signup(client, "key@example.com")
    job = (await client.post("/api/jobs", data={"model": "gemini-4-hydrogen", "api_key": "AIza-my-key"},
                             files=video_files(sample_video))).json()[0]
    async with sessionmaker()() as session:
        row = await session.get(Job, job["id"])
        assert row.api_key_enc and "AIza" not in row.api_key_enc
    await drain()
    assert seen["key"] == "AIza-my-key"
    async with sessionmaker()() as session:
        assert (await session.get(Job, job["id"])).api_key_enc is None
    assert factory  # imported for monkeypatch target clarity


async def test_hosted_job_for_pro_user_uses_server_key_and_bills_minutes(client, sample_video, monkeypatch):
    from app import settings
    from app.engines.mock import MockEngine

    monkeypatch.setenv("GEMINI_API_KEY", "server-key")
    settings.get_settings.cache_clear()
    seen = {}

    def fake_build(model_id, api_key):
        seen["key"] = api_key
        return MockEngine()

    monkeypatch.setattr("app.worker.build_engine", fake_build)
    me = await signup(client, "pro@example.com")
    await make_pro(me["id"])
    models = (await client.get("/api/models")).json()
    assert models["can_use_hosted"] is True
    job = (await client.post("/api/jobs", data={"model": "gemini-4-hydrogen", "mode": "hosted"},
                             files=video_files(sample_video))).json()[0]
    assert job["hosted"] is True
    await drain()
    assert seen["key"] == "server-key"
    me = (await client.get("/api/auth/me")).json()
    assert 0.3 < me["minutes_used"] < 0.5  # 25 seconds


async def test_hosted_quota(client, sample_video, monkeypatch):
    from app import settings
    from app.db import sessionmaker
    from app.models import utcnow

    monkeypatch.setenv("GEMINI_API_KEY", "server-key")
    monkeypatch.setenv("PRO_MONTHLY_MINUTES", "1")
    settings.get_settings.cache_clear()
    monkeypatch.setattr("app.worker.build_engine", lambda m, k: __import__("app.engines.mock", fromlist=["x"]).MockEngine())
    me = await signup(client, "quota@example.com")
    await make_pro(me["id"])
    async with sessionmaker()() as session:  # 0.9 of the 1 minute already used this month
        session.add(Job(user_id=me["id"], filename="old.mp4", video_key="k", srt_key="s", model="gemini-4-hydrogen",
                        hosted=True, status="done", minutes_billed=0.9, finished_at=utcnow()))
        await session.commit()
    # Accepted (some minutes left), then refused by the worker once it knows the length (25 s).
    job = (await client.post("/api/jobs", data={"model": "gemini-4-hydrogen", "mode": "hosted"},
                             files=video_files(sample_video))).json()[0]
    await drain()
    failed = (await client.get(f"/api/jobs/{job['id']}")).json()
    assert failed["status"] == "failed" and "allowance" in failed["error"]
    # Out of minutes entirely: refused up front.
    async with sessionmaker()() as session:
        session.add(Job(user_id=me["id"], filename="old2.mp4", video_key="k2", srt_key="s2", model="gemini-4-hydrogen",
                        hosted=True, status="done", minutes_billed=0.5, finished_at=utcnow()))
        await session.commit()
    blocked = await client.post("/api/jobs", data={"model": "gemini-4-hydrogen", "mode": "hosted"},
                                files=video_files(sample_video))
    assert blocked.status_code == 402


async def test_failed_job_no_audio_then_retry_and_delete(client, silent_video):
    await signup(client, "fail@example.com")
    job = (await client.post("/api/jobs", data={"model": "demo"}, files=video_files(silent_video))).json()[0]
    await drain()
    failed = (await client.get(f"/api/jobs/{job['id']}")).json()
    assert failed["status"] == "failed" and "no audio" in failed["error"] and failed["can_retry"]
    retried = await client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert retried.status_code == 200 and retried.json()["status"] == "queued"
    await drain()
    assert (await client.delete(f"/api/jobs/{job['id']}")).status_code == 204
    assert (await client.get(f"/api/jobs/{job['id']}")).status_code == 404


async def test_cancel_running_job(client, sample_video):
    await signup(client, "cancel@example.com")
    job = (await client.post("/api/jobs", data={"model": "demo"}, files=video_files(sample_video))).json()[0]
    canceled = await client.post(f"/api/jobs/{job['id']}/cancel")
    assert canceled.status_code == 200 and canceled.json()["status"] == "canceled"
    await drain()  # nothing left to claim
    assert (await client.get(f"/api/jobs/{job['id']}")).json()["status"] == "canceled"


async def test_transient_error_requeues_and_resumes(client, sample_video, monkeypatch):
    """A worker that crashes mid-job: the job goes back to the queue and resumes from its chunks."""
    from sqlalchemy import update

    from app.db import sessionmaker
    from app.engines.mock import MockEngine
    from app.models import utcnow

    calls = {"n": 0}

    class Flaky(MockEngine):
        async def transcribe_chunk(self, audio_path, chunk_duration):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("network blip")
            return await super().transcribe_chunk(audio_path, chunk_duration)

    monkeypatch.setattr("app.worker.build_engine", lambda m, k: Flaky())
    monkeypatch.setenv("CHUNK_CONCURRENCY", "1")
    from app import settings
    settings.get_settings.cache_clear()

    await signup(client, "flaky@example.com")
    job = (await client.post("/api/jobs", data={"model": "demo", "chunk_seconds": "10"},
                             files=video_files(sample_video))).json()[0]
    from app.worker import claim_job, run_job

    await run_job(await claim_job())
    mid = (await client.get(f"/api/jobs/{job['id']}")).json()
    assert mid["status"] == "queued", mid
    assert mid["error"].startswith("Retrying"), mid
    assert mid["chunks_done"] == 1, mid
    async with sessionmaker()() as session:  # skip the backoff wait
        await session.execute(update(Job).values(available_at=utcnow()))
        await session.commit()
    await drain()
    done = (await client.get(f"/api/jobs/{job['id']}")).json()
    assert done["status"] == "done"
    assert calls["n"] == 4  # chunk 1, failed chunk 2, then only chunks 2 and 3 again
    srt = (await client.get(f"/api/jobs/{job['id']}/srt")).text
    assert srt.count("Demo subtitle 1\n") == 3  # one cue per chunk start, no duplicates


async def test_srt_is_kept_and_video_removed_after_cleanup(client, sample_video, env):
    from datetime import timedelta

    from sqlalchemy import update

    from app.db import sessionmaker
    from app.models import utcnow
    from app.worker import cleanup_once

    await signup(client, "keep@example.com")
    job = (await client.post("/api/jobs", data={"model": "demo"}, files=video_files(sample_video))).json()[0]
    await drain()
    async with sessionmaker()() as session:  # pretend the job is a year old
        old = utcnow() - timedelta(days=365)
        await session.execute(update(Job).values(created_at=old, updated_at=old, finished_at=old))
        await session.commit()
    await cleanup_once()
    assert not list((env / "data").rglob("*.mp4"))
    srt = await client.get(f"/api/jobs/{job['id']}/srt")
    assert srt.status_code == 200 and "Demo subtitle" in srt.text
    assert [j["id"] for j in (await client.get("/api/jobs")).json()] == [job["id"]]
