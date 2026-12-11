"""PostgreSQL checkpoint saver.

``AsyncPostgresSaver.from_conn_string`` is an async context manager. It takes a
psycopg connection string, not the SQLAlchemy ``+asyncpg`` URL. ``setup`` creates
the checkpoint tables.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.config import get_settings, normalize_psycopg_url


def psycopg_url(database_url: str | None = None) -> str:
    if database_url is None:
        return get_settings().psycopg_database_url
    return normalize_psycopg_url(database_url)


@asynccontextmanager
async def open_checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    async with AsyncPostgresSaver.from_conn_string(psycopg_url()) as saver:
        await saver.setup()
        yield saver
