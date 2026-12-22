"""Apply the initial migration and check the uniqueness rules."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

import asyncpg
import pytest
from asyncpg.exceptions import CheckViolationError, UniqueViolationError

BACKEND = Path(__file__).resolve().parents[2]
REQUIRED_TABLES = {
    "users",
    "oauth_accounts",
    "user_sessions",
    "password_reset_tokens",
    "sse_tickets",
    "research_runs",
    "research_tasks",
    "sources",
    "evidence",
    "execution_events",
    "approvals",
    "reports",
    "report_share_links",
    "evaluation_results",
    "tool_calls",
    "guardrail_profiles",
}


def _dsn() -> str:
    url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://axiom:axiom@localhost:5432/axiom",
    )
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def test_migration_creates_tables_and_unique_constraints() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        check=True,
    )
    asyncio.run(_assert_constraints())


async def _assert_constraints() -> None:
    connection = await asyncpg.connect(_dsn())
    try:
        rows = await connection.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
        names = {row["tablename"] for row in rows}
        assert REQUIRED_TABLES <= names

        await _exercise(connection, _duplicate_event_sequence)
        await _exercise(connection, _duplicate_idempotency_key)
        await _exercise(connection, _second_pending_approval)
        await _exercise(connection, _duplicate_canonical_url)
        await _exercise(connection, _null_canonical_urls_are_allowed)
        await _exercise(connection, _confidence_label_is_fixed)
        await _exercise(connection, _tool_status_is_closed)
        await _exercise(connection, _second_active_share_link)
        await _exercise(connection, _parent_run_lineage_constraints)
        await _auth_constraints(connection)
    finally:
        await connection.close()


async def _exercise(
    connection: asyncpg.Connection,
    body: Callable[[asyncpg.Connection, uuid.UUID], Awaitable[None]],
) -> None:
    run_id = uuid.uuid4()
    transaction = connection.transaction()
    await transaction.start()
    try:
        await connection.execute(
            """
            INSERT INTO research_runs (
                id, question, status, configuration, schema_version,
                created_at, updated_at, current_phase, iteration_count,
                tool_call_count, version
            ) VALUES (
                $1, 'q', 'CREATED', '{}'::jsonb, 1,
                now(), now(), 'Queued', 0, 0, 1
            )
            """,
            run_id,
        )
        await body(connection, run_id)
    finally:
        await transaction.rollback()


async def _insert_task(connection: asyncpg.Connection, run_id: uuid.UUID) -> None:
    await connection.execute(
        """
        INSERT INTO research_tasks (
            id, run_id, task_type, title, question, dependencies, status,
            attempt_count, max_attempts, assigned_worker, version, created_at
        ) VALUES (
            'research-1', $1, 'research', 'title', 'question', '[]'::jsonb,
            'queued', 0, 2, 'researcher', 1, now()
        )
        """,
        run_id,
    )


async def _duplicate_event_sequence(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    insert = """
        INSERT INTO execution_events (
            id, run_id, sequence, event_type, timestamp, payload
        ) VALUES ($1, $2, 1, 'run.created', now(), '{}'::jsonb)
    """
    await connection.execute(insert, uuid.uuid4(), run_id)
    with pytest.raises(UniqueViolationError):
        await connection.execute(insert, uuid.uuid4(), run_id)


async def _duplicate_idempotency_key(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    await _insert_task(connection, run_id)
    insert = """
        INSERT INTO tool_calls (
            id, run_id, task_id, attempt, tool_name, idempotency_key,
            status, request_json, created_at
        ) VALUES (
            $1, $2, 'research-1', 1, 'web_search', 'same-key',
            'started', '{}'::jsonb, now()
        )
    """
    await connection.execute(insert, uuid.uuid4(), run_id)
    with pytest.raises(UniqueViolationError):
        await connection.execute(insert, uuid.uuid4(), run_id)


async def _second_pending_approval(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    insert = """
        INSERT INTO approvals (
            id, run_id, status, reviewer_instruction, created_at
        ) VALUES ($1, $2, 'pending', '', now())
    """
    await connection.execute(insert, uuid.uuid4(), run_id)
    with pytest.raises(UniqueViolationError):
        await connection.execute(insert, uuid.uuid4(), run_id)


async def _duplicate_canonical_url(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    insert = """
        INSERT INTO sources (
            id, run_id, url, canonical_url, title, domain, publisher,
            retrieved_at, content_hash, excerpt, fetch_status
        ) VALUES (
            $1, $2, 'https://example.org/a', 'https://example.org/a',
            'title', 'example.org', 'Example', now(), 'hash', '', 'ok'
        )
    """
    await connection.execute(insert, uuid.uuid4(), run_id)
    with pytest.raises(UniqueViolationError):
        await connection.execute(insert, uuid.uuid4(), run_id)


async def _null_canonical_urls_are_allowed(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    insert = """
        INSERT INTO sources (
            id, run_id, url, title, domain, publisher,
            retrieved_at, content_hash, excerpt, fetch_status
        ) VALUES (
            $1, $2, 'https://example.org/raw', 'title', 'example.org',
            'Example', now(), 'hash', '', 'ok'
        )
    """
    await connection.execute(insert, uuid.uuid4(), run_id)
    await connection.execute(insert, uuid.uuid4(), run_id)


async def _confidence_label_is_fixed(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    await _insert_task(connection, run_id)
    source_id = uuid.uuid4()
    await connection.execute(
        """
        INSERT INTO sources (
            id, run_id, url, title, domain, publisher,
            retrieved_at, content_hash, excerpt, fetch_status
        ) VALUES (
            $1, $2, 'https://example.org/e', 'title', 'example.org',
            'Example', now(), 'hash', 'passage', 'ok'
        )
        """,
        source_id,
        run_id,
    )
    with pytest.raises(CheckViolationError):
        await connection.execute(
            """
            INSERT INTO evidence (
                id, run_id, task_id, source_id, claim, passage, evidence_type,
                support_status, confidence, confidence_label, created_at
            ) VALUES (
                $1, $2, 'research-1', $3, 'claim', 'passage', 'quote',
                'supported', 0.5, 'objective', now()
            )
            """,
            uuid.uuid4(),
            run_id,
            source_id,
        )


async def _tool_status_is_closed(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    await _insert_task(connection, run_id)
    with pytest.raises(CheckViolationError):
        await connection.execute(
            """
            INSERT INTO tool_calls (
                id, run_id, task_id, attempt, tool_name, idempotency_key,
                status, request_json, created_at
            ) VALUES (
                $1, $2, 'research-1', 1, 'calculate', $3,
                'nope', '{}'::jsonb, now()
            )
            """,
            uuid.uuid4(),
            run_id,
            str(uuid.uuid4()),
        )


async def _second_active_share_link(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    report_id = uuid.uuid4()
    await connection.execute(
        """
        INSERT INTO reports (
            id, run_id, markdown, structured_sections, citation_map, created_at
        ) VALUES ($1, $2, '# Report', '{}'::jsonb, '{}'::jsonb, now())
        """,
        report_id,
        run_id,
    )
    insert = """
        INSERT INTO report_share_links (
            id, run_id, report_id, token, token_hash, created_at
        ) VALUES ($1, $2, $3, $4, $5, now())
    """
    await connection.execute(insert, uuid.uuid4(), run_id, report_id, "tok-a", "a" * 64)
    with pytest.raises(UniqueViolationError):
        await connection.execute(insert, uuid.uuid4(), run_id, report_id, "tok-b", "b" * 64)


async def _parent_run_lineage_constraints(
    connection: asyncpg.Connection, run_id: uuid.UUID
) -> None:
    child_id = uuid.uuid4()
    await connection.execute(
        """
        INSERT INTO research_runs (
            id, parent_run_id, question, status, configuration, schema_version,
            created_at, updated_at, current_phase, iteration_count,
            tool_call_count, version
        ) VALUES (
            $1, $2, 'follow-up', 'CREATED', '{}'::jsonb, 1,
            now(), now(), 'Queued', 0, 0, 1
        )
        """,
        child_id,
        run_id,
    )
    self_id = uuid.uuid4()
    with pytest.raises(CheckViolationError):
        await connection.execute(
            """
            INSERT INTO research_runs (
                id, parent_run_id, question, status, configuration, schema_version,
                created_at, updated_at, current_phase, iteration_count,
                tool_call_count, version
            ) VALUES (
                $1, $1, 'self-parent', 'CREATED', '{}'::jsonb, 1,
                now(), now(), 'Queued', 0, 0, 1
            )
            """,
            self_id,
        )


async def _auth_constraints(connection: asyncpg.Connection) -> None:
    transaction = connection.transaction()
    await transaction.start()
    try:
        user_id = uuid.uuid4()
        email = f"constraint-{user_id.hex[:8]}@example.test"
        await connection.execute(
            """
            INSERT INTO users (id, email, role, is_active, created_at, updated_at)
            VALUES ($1, $2, 'user', true, now(), now())
            """,
            user_id,
            email,
        )
        with pytest.raises(UniqueViolationError):
            await connection.execute(
                """
                INSERT INTO users (id, email, role, is_active, created_at, updated_at)
                VALUES ($1, $2, 'user', true, now(), now())
                """,
                uuid.uuid4(),
                email,
            )
    finally:
        await transaction.rollback()

    for bad_email, bad_role in [
        ("UPPER@example.test", "user"),
        ("lower@example.test", "superadmin"),
    ]:
        tx = connection.transaction()
        await tx.start()
        try:
            with pytest.raises(CheckViolationError):
                await connection.execute(
                    """
                    INSERT INTO users (id, email, role, is_active, created_at, updated_at)
                    VALUES ($1, $2, $3, true, now(), now())
                    """,
                    uuid.uuid4(),
                    bad_email,
                    bad_role,
                )
        finally:
            await tx.rollback()

