"""Transactional outbox.

Code that changes state and needs a side effect (an email) calls `add_event` inside the same
database transaction. If the transaction rolls back, the email is never sent; if it commits,
the worker's relay delivers it at least once, retrying with backoff when SMTP is down.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import sessionmaker
from .mailer import send_mail
from .models import OutboxEvent, utcnow
from .settings import get_settings

logger = logging.getLogger("subgen.outbox")

MAX_ATTEMPTS = 8


def add_event(session: AsyncSession, topic: str, payload: dict) -> None:
    session.add(OutboxEvent(topic=topic, payload=payload))


async def _deliver(topic: str, p: dict) -> None:
    base = get_settings().public_url.rstrip("/")
    if topic == "email.verify":
        await send_mail(p["email"], "Confirm your SubGen email",
                        "Welcome to SubGen! Confirm your email address to start generating subtitles.\n\n"
                        "The link is valid for 24 hours.",
                        ("Confirm email", f"{base}/verify-email?token={p['token']}"))
    elif topic == "email.reset":
        await send_mail(p["email"], "Reset your SubGen password",
                        "Someone asked to reset the password of your SubGen account. If it was you, use the "
                        "button below (valid for 1 hour). If not, you can ignore this email.",
                        ("Choose a new password", f"{base}/reset-password?token={p['token']}"))
    elif topic == "email.password_changed":
        await send_mail(p["email"], "Your SubGen password was changed",
                        "The password of your SubGen account was just changed. If this wasn't you, "
                        "reset your password right away.", ("Reset password", f"{base}/forgot-password"))
    elif topic == "email.pro_started":
        await send_mail(p["email"], "Welcome to SubGen Pro",
                        "Thanks for subscribing! You can now pick our hosted models without an API key.",
                        ("Open SubGen", f"{base}/"))
    elif topic == "email.pro_ended":
        await send_mail(p["email"], "Your SubGen Pro subscription ended",
                        "Your Pro subscription is no longer active. You can keep using SubGen with your own "
                        "API key, or subscribe again at any time.", ("See plans", f"{base}/pricing"))
    else:
        logger.warning("Outbox: no handler for topic %s", topic)


def _scrub(payload: dict) -> dict:
    return {k: ("[sent]" if k == "token" else v) for k, v in payload.items()}


async def relay_once(limit: int = 20) -> int:
    """Deliver up to `limit` due events. Returns how many were handled."""
    async with sessionmaker()() as session:
        now = utcnow()
        rows = (await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.processed_at.is_(None), OutboxEvent.available_at <= now)
            .order_by(OutboxEvent.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()
        for event in rows:
            try:
                await _deliver(event.topic, dict(event.payload))
                event.processed_at = utcnow()
                event.payload = _scrub(dict(event.payload))
                event.last_error = None
            except Exception as exc:  # noqa: BLE001 - retried with backoff
                event.attempts += 1
                event.last_error = str(exc)[:1000]
                if event.attempts >= MAX_ATTEMPTS:
                    logger.error("Outbox event %s (%s) gave up: %s", event.id, event.topic, exc)
                    event.processed_at = utcnow()
                else:
                    event.available_at = utcnow() + timedelta(seconds=30 * 2 ** event.attempts)
                    logger.warning("Outbox event %s failed (attempt %s): %s", event.id, event.attempts, exc)
        await session.commit()
        return len(rows)


async def purge_processed(days: int = 14) -> None:
    async with sessionmaker()() as session:
        cutoff = utcnow() - timedelta(days=days)
        await session.execute(delete(OutboxEvent).where(OutboxEvent.processed_at < cutoff))
        await session.commit()
