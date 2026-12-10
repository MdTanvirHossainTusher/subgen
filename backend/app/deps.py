"""Request dependencies: database session, current user, rate limits."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session
from .models import AuthSession, User, utcnow
from .security import aware, token_hash
from .settings import get_settings

SESSION_COOKIE = "subgen_session"
CSRF_HEADER = "x-requested-with"


def client_ip(request: Request) -> str:
    # Uvicorn runs with --proxy-headers behind Caddy, so request.client is the real client.
    return request.client.host if request.client else "unknown"


async def current_user_optional(
    request: Request, session: AsyncSession = Depends(get_session)
) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = (await session.execute(
        select(AuthSession).where(AuthSession.token_hash == token_hash(token))
    )).scalars().first()
    if row is None or aware(row.expires_at) < utcnow():
        return None
    request.state.auth_session_id = row.id
    return await session.get(User, row.user_id)


async def current_user(user: User | None = Depends(current_user_optional)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return user


async def verified_user(user: User = Depends(current_user)) -> User:
    if get_settings().require_email_verification and user.email_verified_at is None:
        raise HTTPException(status_code=403, detail="Confirm your email address first (check your inbox).")
    return user


class RateLimiter:
    """Sliding-window limiter per key, in process memory (one API container per server)."""

    def __init__(self, limit: int, window_seconds: float):
        self.limit = limit
        self.window = window_seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and q[0] <= now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            retry = int(self.window - (now - q[0])) + 1
            raise HTTPException(status_code=429, detail="Too many attempts. Try again in a minute.",
                                headers={"Retry-After": str(retry)})
        q.append(now)
        if len(self.hits) > 50_000:  # bound memory under a flood of distinct keys
            self.hits.clear()


auth_limiter = RateLimiter(limit=20, window_seconds=60)
email_limiter = RateLimiter(limit=5, window_seconds=3600)
upload_limiter = RateLimiter(limit=120, window_seconds=60)


def limit_auth(request: Request) -> None:
    auth_limiter.check(client_ip(request))


async def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admins only.")
    return user
