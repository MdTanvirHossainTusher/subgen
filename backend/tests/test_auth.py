"""Sign-up, sign-in, verification, password reset, CSRF and OAuth account linking."""
from __future__ import annotations

from sqlalchemy import select

from tests.conftest import STRONG, latest_token, signup


async def test_signup_rejects_weak_password(client):
    resp = await client.post("/api/auth/signup", json={"email": "a@example.com", "password": "password123"})
    assert resp.status_code == 400
    assert "uppercase" in resp.json()["detail"] and "special" in resp.json()["detail"]


async def test_signup_signs_in_and_needs_verification(client):
    me = await signup(client, "new@example.com", verify=False)
    assert me["email"] == "new@example.com" and me["email_verified"] is False and me["plan"] == "free"
    # Unverified users can't start jobs.
    resp = await client.post("/api/jobs", data={"model": "demo"}, files={"files": ("a.mp4", b"x", "video/mp4")})
    assert resp.status_code == 403
    token = await latest_token("new@example.com", "email.verify")
    assert (await client.post("/api/auth/verify-email", json={"token": token})).status_code == 200
    assert (await client.get("/api/auth/me")).json()["email_verified"] is True
    # A token works once.
    assert (await client.post("/api/auth/verify-email", json={"token": token})).status_code == 400


async def test_duplicate_email_is_rejected_case_insensitively(client):
    await signup(client, "dup@example.com")
    resp = await client.post("/api/auth/signup", json={"email": "DUP@example.com", "password": STRONG})
    assert resp.status_code == 409


async def test_login_logout_and_wrong_password(client):
    await signup(client, "login@example.com")
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401
    bad = await client.post("/api/auth/login", json={"email": "login@example.com", "password": "Wr0ng!Password"})
    assert bad.status_code == 401
    unknown = await client.post("/api/auth/login", json={"email": "nobody@example.com", "password": STRONG})
    assert unknown.status_code == 401 and unknown.json()["detail"] == bad.json()["detail"]
    ok = await client.post("/api/auth/login", json={"email": "Login@Example.com", "password": STRONG})
    assert ok.status_code == 200
    assert (await client.get("/api/auth/me")).status_code == 200


async def test_account_locks_after_repeated_failures(client):
    await signup(client, "lock@example.com")
    await client.post("/api/auth/logout")
    for _ in range(5):
        await client.post("/api/auth/login", json={"email": "lock@example.com", "password": "Wr0ng!Password"})
    locked = await client.post("/api/auth/login", json={"email": "lock@example.com", "password": STRONG})
    assert locked.status_code == 429


async def test_session_cookie_is_httponly(client):
    resp = await client.post("/api/auth/signup", json={"email": "c@example.com", "password": STRONG})
    cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


async def test_writes_without_csrf_header_are_refused(client):
    resp = await client.post("/api/auth/login", json={"email": "x@example.com", "password": STRONG},
                             headers={"X-Requested-With": ""})
    assert resp.status_code == 403


async def test_forgot_and_reset_password(client):
    await signup(client, "reset@example.com")
    await client.post("/api/auth/logout")
    assert (await client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})).status_code == 202
    # Unknown emails get the same answer.
    assert (await client.post("/api/auth/forgot-password", json={"email": "no@example.com"})).status_code == 202
    token = await latest_token("reset@example.com", "email.reset")
    weak = await client.post("/api/auth/reset-password", json={"token": token, "password": "weak"})
    assert weak.status_code == 400
    new = "N3w!Password99"
    assert (await client.post("/api/auth/reset-password", json={"token": token, "password": new})).status_code == 200
    await client.post("/api/auth/logout")
    old = await client.post("/api/auth/login", json={"email": "reset@example.com", "password": STRONG})
    assert old.status_code == 401
    assert (await client.post("/api/auth/login", json={"email": "reset@example.com", "password": new})).status_code == 200


async def test_change_password_requires_current(client):
    await signup(client, "change@example.com")
    bad = await client.post("/api/auth/change-password", json={"current_password": "nope", "new_password": "N3w!Password99"})
    assert bad.status_code == 400
    ok = await client.post("/api/auth/change-password", json={"current_password": STRONG, "new_password": "N3w!Password99"})
    assert ok.status_code == 200


async def test_delete_account(client):
    await signup(client, "bye@example.com")
    wrong = await client.post("/api/auth/delete-account", json={"confirm_email": "other@example.com"})
    assert wrong.status_code == 400
    assert (await client.post("/api/auth/delete-account", json={"confirm_email": "bye@example.com"})).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_public_config_and_oauth_providers(client, monkeypatch):
    cfg = (await client.get("/api/config")).json()
    assert cfg["oauth_providers"] == [] and cfg["billing_enabled"] is True
    assert cfg["company"]["url"] == "https://designfly24.com"
    assert (await client.get("/api/auth/oauth/google/start")).status_code == 404


async def test_oauth_callback_creates_and_links_accounts(client, monkeypatch):
    from app import settings
    from app.routers import oauth

    monkeypatch.setenv("GITHUB_CLIENT_ID", "id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "secret")
    settings.get_settings.cache_clear()

    start = await client.get("/api/auth/oauth/github/start")
    assert start.status_code == 302 and "code_challenge=" in start.headers["location"]
    state = start.headers["location"].split("state=")[1].split("&")[0]

    # Someone registered the victim's email with their own password but never verified it.
    await signup(client, "victim@example.com", verify=False)
    await client.post("/api/auth/logout")

    async def fake_profile(name, http, code, verifier):
        assert verifier
        return "gh-42", "Victim@Example.com", "Victim"

    monkeypatch.setattr(oauth, "_profile", fake_profile)
    bad_state = await client.get("/api/auth/oauth/github/callback", params={"code": "c", "state": "nope"})
    assert bad_state.status_code == 303 and "error=state" in bad_state.headers["location"]
    # A failed callback burns the state cookie, so start again.
    start = await client.get("/api/auth/oauth/github/start")
    state = start.headers["location"].split("state=")[1].split("&")[0]

    resp = await client.get("/api/auth/oauth/github/callback", params={"code": "c", "state": state})
    assert resp.status_code == 303 and resp.headers["location"] == "/"
    me = (await client.get("/api/auth/me")).json()
    assert me["email"] == "victim@example.com" and me["email_verified"] and me["has_password"] is False

    from app.db import sessionmaker
    from app.models import OAuthAccount

    async with sessionmaker()() as session:
        links = (await session.execute(select(OAuthAccount))).scalars().all()
    assert len(links) == 1 and links[0].provider_user_id == "gh-42"
