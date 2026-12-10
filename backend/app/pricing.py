"""Plan settings an admin can change at run time (Admin page), falling back to the environment.

Rows in `app_settings` override the matching Settings field; deleting a row restores the default.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AppSetting
from .settings import get_settings

# key -> (type, min, max) for numbers; strings are validated in the admin router.
FIELDS: dict[str, type] = {
    "pro_price_label": str,
    "stripe_payment_link": str,
    "pro_monthly_minutes": int,
    "free_max_active_jobs": int,
    "pro_max_active_jobs": int,
}


@dataclass(frozen=True)
class Pricing:
    pro_price_label: str
    stripe_payment_link: str
    pro_monthly_minutes: int
    free_max_active_jobs: int
    pro_max_active_jobs: int

    def as_dict(self) -> dict:
        return asdict(self)

    def max_active_jobs(self, is_pro: bool) -> int:
        return self.pro_max_active_jobs if is_pro else self.free_max_active_jobs


def defaults() -> Pricing:
    s = get_settings()
    return Pricing(**{key: getattr(s, key) for key in FIELDS})


async def get_pricing(session: AsyncSession) -> Pricing:
    values = defaults().as_dict()
    rows = (await session.execute(select(AppSetting).where(AppSetting.key.in_(FIELDS)))).scalars()
    for row in rows:
        try:
            values[row.key] = FIELDS[row.key](row.value)
        except (TypeError, ValueError):
            continue  # a bad row never takes the site down; the default applies
    return Pricing(**values)
