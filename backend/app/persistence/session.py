"""Async session factory and the health probe.

Online schema changes use this same ``DATABASE_URL`` (asyncpg). Alembic does
not need a second sync URL.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


def create_engine() -> AsyncEngine:
    return create_async_engine(get_settings().database_url, pool_pre_ping=True)


def create_sessionmaker(
    engine: AsyncEngine | None = None,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine or create_engine(), expire_on_commit=False)


_shared: async_sessionmaker[AsyncSession] | None = None


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """One engine for the API and the worker process."""

    global _shared
    if _shared is None:
        _shared = create_sessionmaker(create_engine())
    return _shared


async def database_is_up() -> bool:
    """Return whether ``SELECT 1`` succeeds. Connection failures stay internal."""

    engine = create_async_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 2},
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
    finally:
        await engine.dispose()
