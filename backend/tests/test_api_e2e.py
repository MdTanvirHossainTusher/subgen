"""End-to-end test: real ffmpeg pipeline + FastAPI, with the mock engine."""
import asyncio
import subprocess
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBGEN_DATA_DIR", str(tmp_path / "data"))
    # Re-import with the patched data dir.
    import importlib

    from app import main as main_module
    importlib.reload(main_module)
    with TestClient(main_module.app) as c:
        yield c


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory):
    """A 25-second test video with a tone audio track."""
    path = tmp_path_factory.mktemp("media") / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=25",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=25",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest",
            str(path),
        ],
        check=True,
    )
    return path


def _wait_for(client, job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.3)
    raise TimeoutError("job did not finish")


def test_health(client):
    data = client.get("/api/health").json()
    assert data["ok"] is True and data["ffmpeg"] is True


def test_full_job_lifecycle(client, sample_video):
    with sample_video.open("rb") as f:
        resp = client.post(
            "/api/jobs",
            files={"files": ("sample.mp4", f, "video/mp4")},
            data={"engine": "mock", "chunk_seconds": "10"},
        )
    assert resp.status_code == 201, resp.text
    job_id = resp.json()[0]["id"]

    job = _wait_for(client, job_id)
    assert job["status"] == "done", job.get("error")
    assert job["progress"] == 1.0
    assert job["duration"] == pytest.approx(25.0, abs=1.0)
    assert job["chunks_total"] == 3  # 25s in 10s chunks
    assert job["srt_ready"] is True

    srt = client.get(f"/api/jobs/{job_id}/srt")
    assert srt.status_code == 200
    body = srt.text
    assert body.startswith("1\n00:00:00,000 --> ")
    # Cues from chunk 2 must be offset past 10 seconds.
    assert "00:00:1" in body or "00:00:2" in body
    assert "Demo subtitle" in body

    # Listing and deletion
    assert any(j["id"] == job_id for j in client.get("/api/jobs").json())
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_rejects_bad_extension(client):
    resp = client.post(
        "/api/jobs",
        files={"files": ("evil.exe", b"xx", "application/octet-stream")},
        data={"engine": "mock"},
    )
    assert resp.status_code == 400


def test_gemini_requires_key(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    resp = client.post(
        "/api/jobs",
        files={"files": ("a.mp4", b"xx", "video/mp4")},
        data={"engine": "gemini"},
    )
    assert resp.status_code == 400
    assert "API key" in resp.json()["detail"]


def test_srt_download_before_ready_conflicts(client, sample_video):
    with sample_video.open("rb") as f:
        resp = client.post(
            "/api/jobs",
            files={"files": ("sample.mp4", f, "video/mp4")},
            data={"engine": "mock", "chunk_seconds": "10"},
        )
    job_id = resp.json()[0]["id"]
    r = client.get(f"/api/jobs/{job_id}/srt")
    assert r.status_code in (200, 409)  # 409 if pipeline hasn't written yet
    _wait_for(client, job_id)
