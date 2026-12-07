"""PostgreSQL checkpoint saver.

``AsyncPostgresSaver.from_conn_string`` is an async context manager. It takes a
psycopg connection string, not the SQLAlchemy ``+asyncpg`` URL. ``setup`` creates
the checkpoint tables.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.config import get_settings


def psycopg_url(database_url: str | None = None) -> str:
    url = database_url if database_url is not None else get_settings().database_url
    return url.replace("postgresql+asyncpg://", "postgresql://", 1).replace(
        "postgres+asyncpg://", "postgresql://", 1
    )


@asynccontextmanager
async def open_checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    async with AsyncPostgresSaver.from_conn_string(psycopg_url()) as saver:
        await saver.setup()
        yield saver
