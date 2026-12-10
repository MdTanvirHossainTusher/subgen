"""Alembic migrations, run against DATABASE_URL (async drivers)."""
import asyncio

from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app import models  # noqa: F401 - registers the tables
from app.db import Base
from app.settings import get_settings

target_metadata = Base.metadata


def _configure(connection=None, url=None):
    context.configure(connection=connection, url=url, target_metadata=target_metadata,
                      render_as_batch=True, compare_type=True)


def run_offline() -> None:
    _configure(url=get_settings().database_url)
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
