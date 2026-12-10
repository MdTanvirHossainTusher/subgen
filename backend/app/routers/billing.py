"""SubGen Pro through a Stripe Payment Link.

Checkout: the user is sent to the Payment Link with `client_reference_id=<user id>`, so the
`checkout.session.completed` webhook knows whom to upgrade. Subscription changes
(`customer.subscription.updated/deleted`) keep the plan in sync. Every event id is recorded in
`stripe_events` in the same transaction as its effect, so a redelivered event is applied once.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from urllib.parse import urlencode

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outbox
from ..db import get_session
from ..deps import current_user, verified_user
from ..models import Plan, StripeEvent, User
from ..pricing import get_pricing
from ..settings import get_settings

logger = logging.getLogger("subgen.billing")
router = APIRouter(prefix="/api/billing", tags=["billing"])

PRO_STATUSES = {"active", "trialing", "past_due"}  # past_due: Stripe is still retrying the card


@router.get("")
async def billing_status(user: User = Depends(current_user),
                         session: AsyncSession = Depends(get_session)) -> dict:
    s = get_settings()
    p = await get_pricing(session)
    return {
        "plan": user.plan,
        "subscription_status": user.subscription_status,
        "current_period_end": user.current_period_end.isoformat() if user.current_period_end else None,
        "checkout_available": bool(p.stripe_payment_link),
        "portal_available": bool(s.stripe_secret_key and user.stripe_customer_id),
        "price_label": p.pro_price_label,
        "monthly_minutes": p.pro_monthly_minutes,
    }


@router.post("/checkout")
async def checkout(user: User = Depends(verified_user),
                   session: AsyncSession = Depends(get_session)) -> dict:
    link = (await get_pricing(session)).stripe_payment_link
    if not link:
        raise HTTPException(status_code=503, detail="Payments are not set up yet.")
    if user.is_pro:
        raise HTTPException(status_code=409, detail="You already have SubGen Pro.")
    query = urlencode({"client_reference_id": user.id, "prefilled_email": user.email})
    sep = "&" if "?" in link else "?"
    return {"url": f"{link}{sep}{query}"}


@router.post("/portal")
async def portal(user: User = Depends(current_user)) -> dict:
    s = get_settings()
    if not (s.stripe_secret_key and user.stripe_customer_id):
        raise HTTPException(status_code=404, detail="No billing account yet.")
    client = stripe.StripeClient(s.stripe_secret_key)
    try:
        session = await asyncio.to_thread(lambda: client.v1.billing_portal.sessions.create(params={
            "customer": user.stripe_customer_id, "return_url": f"{s.public_url.rstrip('/')}/account"}))
    except stripe.StripeError as exc:
        logger.warning("Stripe portal failed: %s", exc)
        raise HTTPException(status_code=502, detail="The billing portal could not be opened. Try again.") from exc
    return {"url": session.url}


def _period_end(sub: dict) -> datetime | None:
    ts = sub.get("current_period_end")
    if ts is None:  # newer API versions keep it on the subscription items
        items = (sub.get("items") or {}).get("data") or []
        ts = items[0].get("current_period_end") if items else None
    return datetime.fromtimestamp(int(ts), tz=timezone.utc) if ts else None


async def _set_plan(session: AsyncSession, user: User, status: str | None, period_end: datetime | None) -> None:
    was_pro = user.is_pro
    user.subscription_status = status
    user.current_period_end = period_end
    user.plan = Plan.PRO.value if status in PRO_STATUSES else Plan.FREE.value
    if user.is_pro and not was_pro:
        outbox.add_event(session, "email.pro_started", {"email": user.email})
    elif was_pro and not user.is_pro:
        outbox.add_event(session, "email.pro_ended", {"email": user.email})


async def apply_event(session: AsyncSession, event: dict) -> None:
    kind = event["type"]
    obj = event["data"]["object"]
    if kind == "checkout.session.completed":
        user_id = obj.get("client_reference_id")
        user = await session.get(User, user_id) if user_id else None
        if user is None and obj.get("customer_details", {}).get("email"):
            email = obj["customer_details"]["email"].strip().lower()
            user = (await session.execute(select(User).where(User.email == email))).scalars().first()
        if user is None:
            logger.error("Stripe checkout %s matches no user", obj.get("id"))
            return
        if obj.get("customer"):
            user.stripe_customer_id = obj["customer"]
        if obj.get("subscription"):
            user.stripe_subscription_id = obj["subscription"]
        if obj.get("mode") == "subscription" and obj.get("payment_status") in ("paid", "no_payment_required"):
            await _set_plan(session, user, "active", user.current_period_end)
    elif kind in ("customer.subscription.created", "customer.subscription.updated",
                  "customer.subscription.deleted"):
        user = (await session.execute(select(User).where(
            (User.stripe_subscription_id == obj["id"]) | (User.stripe_customer_id == obj.get("customer"))
        ))).scalars().first()
        if user is None:
            logger.warning("Stripe subscription %s matches no user yet", obj.get("id"))
            return
        if user.stripe_subscription_id and user.stripe_subscription_id != obj["id"] and kind.endswith("deleted"):
            return  # an old subscription ended; the user has a newer one
        user.stripe_subscription_id = obj["id"]
        user.stripe_customer_id = obj.get("customer") or user.stripe_customer_id
        status = "canceled" if kind.endswith("deleted") else obj.get("status")
        await _set_plan(session, user, status, _period_end(obj))


@router.post("/webhook")
async def webhook(request: Request, session: AsyncSession = Depends(get_session)) -> dict:
    s = get_settings()
    if not s.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook not configured.")
    payload = await request.body()
    try:
        stripe.Webhook.construct_event(payload, request.headers.get("stripe-signature", ""),
                                       s.stripe_webhook_secret)
    except (ValueError, stripe.SignatureVerificationError) as exc:
        raise HTTPException(status_code=400, detail="Invalid signature.") from exc
    event = json.loads(payload)  # signature verified: work on plain dicts
    if await session.get(StripeEvent, event["id"]):
        return {"received": True, "duplicate": True}
    session.add(StripeEvent(id=event["id"], type=event["type"]))
    await apply_event(session, event)
    try:
        await session.commit()
    except IntegrityError:  # the same event delivered twice at the same moment
        await session.rollback()
        return {"received": True, "duplicate": True}
    return {"received": True}
