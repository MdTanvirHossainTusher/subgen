"""Stripe Payment Link checkout and webhooks (signed exactly like Stripe signs them)."""
from __future__ import annotations

import hashlib
import hmac
import json
import time

from sqlalchemy import select

from tests.conftest import signup


def signed(event: dict, secret: str = "whsec_test") -> tuple[bytes, dict]:
    payload = json.dumps(event).encode()
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return payload, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


def event(event_id: str, kind: str, obj: dict) -> dict:
    return {"id": event_id, "object": "event", "type": kind, "data": {"object": obj}}


async def post_event(client, evt: dict, secret: str = "whsec_test"):
    payload, headers = signed(evt, secret)
    # Stripe sends no X-Requested-With: the webhook must work without it.
    return await client.post("/api/billing/webhook", content=payload, headers={**headers, "X-Requested-With": ""})


async def topics() -> list[str]:
    from app.db import sessionmaker
    from app.models import OutboxEvent

    async with sessionmaker()() as session:
        return [e.topic for e in (await session.execute(select(OutboxEvent))).scalars().all()]


async def test_checkout_link_carries_user(client):
    me = await signup(client, "buyer@example.com")
    url = (await client.post("/api/billing/checkout")).json()["url"]
    assert url.startswith("https://buy.stripe.com/test_123?")
    assert f"client_reference_id={me['id']}" in url and "prefilled_email=buyer%40example.com" in url


async def test_webhook_rejects_bad_signature(client):
    resp = await post_event(client, event("evt_bad", "checkout.session.completed", {}), secret="whsec_wrong")
    assert resp.status_code == 400


async def test_subscription_lifecycle_is_idempotent(client):
    me = await signup(client, "sub@example.com")
    completed = event("evt_1", "checkout.session.completed", {
        "id": "cs_1", "mode": "subscription", "payment_status": "paid", "client_reference_id": me["id"],
        "customer": "cus_1", "subscription": "sub_1"})
    assert (await post_event(client, completed)).status_code == 200
    again = await post_event(client, completed)
    assert again.json().get("duplicate") is True
    me = (await client.get("/api/auth/me")).json()
    assert me["plan"] == "pro" and me["minutes_quota"] > 0
    assert (await topics()).count("email.pro_started") == 1

    updated = event("evt_2", "customer.subscription.updated", {
        "id": "sub_1", "customer": "cus_1", "status": "active",
        "items": {"data": [{"current_period_end": 1893456000}]}})
    assert (await post_event(client, updated)).status_code == 200
    me = (await client.get("/api/auth/me")).json()
    assert me["current_period_end"].startswith("2030-01-01")

    deleted = event("evt_3", "customer.subscription.deleted", {"id": "sub_1", "customer": "cus_1", "status": "canceled"})
    assert (await post_event(client, deleted)).status_code == 200
    me = (await client.get("/api/auth/me")).json()
    assert me["plan"] == "free" and me["subscription_status"] == "canceled"
    assert "email.pro_ended" in await topics()


async def test_checkout_matches_by_email_without_reference(client):
    await signup(client, "byemail@example.com")
    evt = event("evt_9", "checkout.session.completed", {
        "id": "cs_9", "mode": "subscription", "payment_status": "paid",
        "customer_details": {"email": "ByEmail@example.com"}, "customer": "cus_9", "subscription": "sub_9"})
    assert (await post_event(client, evt)).status_code == 200
    assert (await client.get("/api/auth/me")).json()["plan"] == "pro"


async def test_portal_needs_customer(client):
    await signup(client, "noportal@example.com")
    assert (await client.post("/api/billing/portal")).status_code == 404
    status = (await client.get("/api/billing")).json()
    assert status["checkout_available"] is True and status["portal_available"] is False


async def test_outbox_relay_sends_and_scrubs_tokens(client, monkeypatch):
    from app import outbox
    from app.db import sessionmaker
    from app.models import OutboxEvent

    sent = []

    async def fake_send(to, subject, text, button=None):
        sent.append((to, subject, button))

    monkeypatch.setattr(outbox, "send_mail", fake_send)
    await signup(client, "mail@example.com", verify=False)
    assert await outbox.relay_once() >= 1
    assert sent and sent[0][0] == "mail@example.com" and "verify-email?token=" in sent[0][2][1]
    async with sessionmaker()() as session:
        row = (await session.execute(select(OutboxEvent))).scalars().first()
        assert row.processed_at is not None and row.payload["token"] == "[sent]"
    assert await outbox.relay_once() == 0  # delivered once
