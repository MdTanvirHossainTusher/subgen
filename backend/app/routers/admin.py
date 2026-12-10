"""Admin-only endpoints: plan prices and limits, and a few site numbers."""
from __future__ import annotations

from datetime import timedelta
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import admin_user
from ..models import AppSetting, Job, Plan, User, utcnow
from ..pricing import FIELDS, defaults, get_pricing

router = APIRouter(prefix="/api/admin", tags=["admin"])

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Link = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class PricingUpdate(BaseModel):
    """Only the fields sent are changed. null resets a field to its default from the environment."""
    pro_price_label: Label | None = None
    stripe_payment_link: Link | None = None
    pro_monthly_minutes: int | None = Field(default=None, ge=0, le=100_000)
    free_max_active_jobs: int | None = Field(default=None, ge=1, le=100)
    pro_max_active_jobs: int | None = Field(default=None, ge=1, le=100)


def _check_link(link: str) -> None:
    """Empty (turns payments off) or a Stripe-hosted https page, so the checkout can't be pointed elsewhere."""
    if not link:
        return
    url = urlparse(link)
    host = (url.hostname or "").lower()
    if url.scheme != "https" or not (host == "stripe.com" or host.endswith(".stripe.com")):
        raise HTTPException(status_code=400, detail="The payment link must be a Stripe link "
                                                    "(https://buy.stripe.com/…), or empty to turn payments off.")


async def _pricing_view(session: AsyncSession) -> dict:
    overridden = set((await session.execute(select(AppSetting.key))).scalars())
    return {"values": (await get_pricing(session)).as_dict(), "defaults": defaults().as_dict(),
            "overridden": sorted(overridden & set(FIELDS))}


@router.get("/pricing")
async def read_pricing(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)) -> dict:
    return await _pricing_view(session)


@router.put("/pricing")
async def update_pricing(body: PricingUpdate, admin: User = Depends(admin_user),
                         session: AsyncSession = Depends(get_session)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to change.")
    if changes.get("stripe_payment_link"):
        _check_link(changes["stripe_payment_link"])
    for key, value in changes.items():
        row = await session.get(AppSetting, key)
        if value is None:
            if row is not None:
                await session.delete(row)
            continue
        if row is None:
            session.add(AppSetting(key=key, value=str(value), updated_by=admin.email))
        else:
            row.value, row.updated_by = str(value), admin.email
    await session.commit()
    return await _pricing_view(session)


@router.get("/stats")
async def stats(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)) -> dict:
    async def count(stmt) -> int:
        return int((await session.execute(stmt)).scalar_one())

    since = utcnow() - timedelta(days=30)
    return {
        "users": await count(select(func.count()).select_from(User)),
        "pro_users": await count(select(func.count()).select_from(User).where(User.plan == Plan.PRO.value)),
        "jobs_30d": await count(select(func.count()).select_from(Job).where(Job.created_at >= since)),
        "hosted_minutes_30d": round(float((await session.execute(
            select(func.coalesce(func.sum(Job.duration), 0.0))
            .where(Job.hosted.is_(True), Job.created_at >= since))).scalar_one()) / 60, 1),
    }
