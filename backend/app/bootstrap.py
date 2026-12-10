"""Creates or updates the admin account from ADMIN_EMAIL / ADMIN_PASSWORD.

Runs after `alembic upgrade head` (the migrate service): `python -m app.bootstrap`. Idempotent: an
existing account with that email becomes an admin, confirmed, with the configured password.
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from . import db
from .models import AuthSession, User, utcnow
from .security import hash_password, password_problems, verify_password
from .settings import get_settings

logger = logging.getLogger("subgen.bootstrap")


async def ensure_admin() -> str | None:
    """Returns what was done ('created' / 'updated' / 'unchanged'), or None when not configured."""
    s = get_settings()
    email = s.admin_email.strip().lower()
    if not email or not s.admin_password:
        return None
    # The admin password may contain the email name ("admin"), but must pass every other rule.
    problems = password_problems(s.admin_password)
    if problems:
        raise SystemExit("ADMIN_PASSWORD is too weak: needs " + ", ".join(problems))

    async with db.sessionmaker()() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalars().first()
        if user is None:
            session.add(User(email=email, name="Admin", password_hash=hash_password(s.admin_password),
                             email_verified_at=utcnow(), is_admin=True))
            result = "created"
        else:
            result = "unchanged"
            if not user.is_admin or user.email_verified_at is None:
                user.is_admin = True
                user.email_verified_at = user.email_verified_at or utcnow()
                result = "updated"
            if not verify_password(user.password_hash, s.admin_password):
                user.password_hash = hash_password(s.admin_password)
                user.failed_logins = 0
                user.locked_until = None
                # A changed admin password signs out every existing admin session.
                for old in (await session.execute(
                        select(AuthSession).where(AuthSession.user_id == user.id))).scalars():
                    await session.delete(old)
                result = "updated"
        await session.commit()
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = asyncio.run(ensure_admin())
    logger.info("admin account: %s", result or "not configured (set ADMIN_EMAIL and ADMIN_PASSWORD)")


if __name__ == "__main__":
    main()
