"""Social sign-in (Google, GitHub) with the OAuth 2.0 authorization-code flow + PKCE.

`start` stores a random state and PKCE verifier in a short-lived httpOnly cookie and redirects to
the provider; `callback` checks the state, exchanges the code, reads the verified email, then
finds (or links, or creates) the account and signs the browser in.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import limit_auth
from ..models import AuthSession, OAuthAccount, User, utcnow
from ..settings import get_settings
from .auth import normalize_email, start_session

router = APIRouter(prefix="/api/auth/oauth", tags=["auth"])

STATE_COOKIE = "subgen_oauth"


@dataclass(frozen=True)
class Provider:
    name: str
    authorize_url: str
    token_url: str
    scope: str


PROVIDERS = {
    "google": Provider("google", "https://accounts.google.com/o/oauth2/v2/auth",
                       "https://oauth2.googleapis.com/token", "openid email profile"),
    "github": Provider("github", "https://github.com/login/oauth/authorize",
                       "https://github.com/login/oauth/access_token", "read:user user:email"),
}


def credentials(name: str) -> tuple[str, str]:
    s = get_settings()
    return {
        "google": (s.google_client_id, s.google_client_secret),
        "github": (s.github_client_id, s.github_client_secret),
    }.get(name, ("", ""))


def enabled_providers() -> list[str]:
    return [name for name in PROVIDERS if all(credentials(name))]


def _provider(name: str) -> Provider:
    if name not in PROVIDERS or not all(credentials(name)):
        raise HTTPException(status_code=404, detail="This sign-in method is not available.")
    return PROVIDERS[name]


def callback_url(name: str) -> str:
    return f"{get_settings().public_url.rstrip('/')}/api/auth/oauth/{name}/callback"


def _fail(reason: str) -> RedirectResponse:
    resp = RedirectResponse(f"/login?{urlencode({'error': reason})}", status_code=303)
    resp.delete_cookie(STATE_COOKIE, path="/api/auth/oauth")
    return resp


@router.get("/{name}/start", dependencies=[Depends(limit_auth)])
async def start(name: str) -> RedirectResponse:
    provider = _provider(name)
    client_id, _ = credentials(name)
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "client_id": client_id, "redirect_uri": callback_url(name), "response_type": "code",
        "scope": provider.scope, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if name == "google":
        params["prompt"] = "select_account"
    resp = RedirectResponse(f"{provider.authorize_url}?{urlencode(params)}", status_code=302)
    resp.set_cookie(STATE_COOKIE, json.dumps({"p": name, "s": state, "v": verifier}), max_age=600,
                    httponly=True, secure=get_settings().cookie_secure, samesite="lax", path="/api/auth/oauth")
    return resp


async def _profile(name: str, client: httpx.AsyncClient, code: str, verifier: str) -> tuple[str, str, str]:
    """Return (provider user id, verified email, display name)."""
    provider = PROVIDERS[name]
    client_id, client_secret = credentials(name)
    token_resp = await client.post(provider.token_url, headers={"Accept": "application/json"}, data={
        "client_id": client_id, "client_secret": client_secret, "code": code,
        "redirect_uri": callback_url(name), "grant_type": "authorization_code", "code_verifier": verifier})
    token_resp.raise_for_status()
    access = token_resp.json().get("access_token")
    if not access:
        raise ValueError("no access token")
    auth = {"Authorization": f"Bearer {access}", "Accept": "application/json"}
    if name == "google":
        info = (await client.get("https://openidconnect.googleapis.com/v1/userinfo", headers=auth)).json()
        if not info.get("email") or not info.get("email_verified"):
            raise ValueError("Google account has no verified email")
        return str(info["sub"]), info["email"], info.get("name", "")
    user = (await client.get("https://api.github.com/user", headers=auth)).json()
    emails = (await client.get("https://api.github.com/user/emails", headers=auth)).json()
    verified = [e for e in emails if isinstance(e, dict) and e.get("verified")]
    primary = next((e for e in verified if e.get("primary")), verified[0] if verified else None)
    if not primary:
        raise ValueError("GitHub account has no verified email")
    return str(user["id"]), primary["email"], user.get("name") or user.get("login", "")


@router.get("/{name}/callback")
async def callback(name: str, request: Request, code: str = "", state: str = "", error: str = "",
                   session: AsyncSession = Depends(get_session)):
    if name not in PROVIDERS:
        return _fail("unknown_provider")
    if error or not code:
        return _fail("cancelled")
    try:
        saved = json.loads(request.cookies.get(STATE_COOKIE, "{}"))
    except json.JSONDecodeError:
        saved = {}
    if saved.get("p") != name or not state or not secrets.compare_digest(saved.get("s", ""), state):
        return _fail("state")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            provider_id, email, display = await _profile(name, client, code, saved.get("v", ""))
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return _fail("provider")

    email = normalize_email(email)
    link = (await session.execute(select(OAuthAccount).where(
        OAuthAccount.provider == name, OAuthAccount.provider_user_id == provider_id))).scalars().first()
    if link:
        user = await session.get(User, link.user_id)
    else:
        # The provider verified this email, so it is safe to link it to an existing account.
        user = (await session.execute(select(User).where(User.email == email))).scalars().first()
        if user is None:
            user = User(email=email, name=(display or "")[:120], email_verified_at=utcnow())
            session.add(user)
            await session.flush()
        elif user.email_verified_at is None:
            # Never confirmed: the password may have been set by someone who doesn't own this inbox
            # (account pre-hijacking). Drop it and their sessions; the real owner can set a new one.
            user.password_hash = None
            await session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        session.add(OAuthAccount(user_id=user.id, provider=name, provider_user_id=provider_id))
    if user is None:
        return _fail("account")
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    user.failed_logins = 0
    user.locked_until = None
    resp = RedirectResponse("/", status_code=303)
    await start_session(session, user, request, resp)
    await session.commit()
    resp.delete_cookie(STATE_COOKIE, path="/api/auth/oauth")
    return resp
