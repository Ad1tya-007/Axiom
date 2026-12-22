"""Repository transactions against Postgres."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.state_machine import RunEvent, frontend_status
from app.persistence.models import Evidence, ResearchRun
from app.persistence.repositories import (
    NewEvidence,
    NewSource,
    ResearchRepository,
    TransitionConflict,
)
from app.persistence.session import create_engine, create_sessionmaker

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        check=True,
    )


def _source(url: str, canonical: str | None = None) -> NewSource:
    return NewSource(
        url=url,
        canonical_url=canonical,
        title="Notes",
        domain="example.org",
        publisher="Example",
        content_hash="hash",
        excerpt="a passage",
        fetch_status="ok",
    )


def _evidence(index: int, claim: str) -> NewEvidence:
    return NewEvidence(
        source_index=index,
        claim=claim,
        passage="a passage",
        evidence_type="quote",
        support_status="supported",
        confidence=Decimal("0.8"),
    )


async def _run_and_task(repo: ResearchRepository) -> tuple[uuid.UUID, str]:
    run = await repo.create_run(question="How does replay work?", configuration={"depth": "survey"})
    await repo.apply_transition(run.id, "CREATED", run.version, RunEvent.START_PLANNING)
    run = await repo.get_run(run.id)
    await repo.apply_transition(run.id, "PLANNING", run.version, RunEvent.ACCEPT_PLAN)
    await repo.create_task(
        run_id=run.id,
        task_id="research-1",
        task_type="research",
        title="Replay",
        question="What does the source say?",
        dependencies=[],
        assigned_worker="researcher",
    )
    async with repo.session.begin():
        task = await repo.get_task(run.id, "research-1")
        assert task is not None
        task.status = "running"
        task.attempt_count = 1
    return run.id, "research-1"


def test_transition_is_read_back_with_frontend_labels() -> None:
    _upgrade()
    asyncio.run(_transition_labels())


async def _transition_labels() -> None:
    engine = create_engine()
    try:
        maker = create_sessionmaker(engine)
        async with maker() as session:
            repo = ResearchRepository(session)
            created = await repo.create_run(question="How does replay work?", configuration={})
            run_id = created.id
            version = created.version
        async with maker() as session:
            repo = ResearchRepository(session)
            await repo.apply_transition(run_id, "CREATED", version, RunEvent.START_PLANNING)
        async with maker() as session:
            stored = await ResearchRepository(session).get_run(run_id)
        labels = frontend_status(stored.status)
        assert labels.status == "queued"
        assert labels.phase == "Planning"
        assert stored.current_phase == "Planning"
    finally:
        await engine.dispose()


def test_concurrent_transitions_one_wins() -> None:
    _upgrade()
    asyncio.run(_concurrent_transitions())


async def _concurrent_transitions() -> None:
    engine = create_engine()
    try:
        maker = create_sessionmaker(engine)
        async with maker() as session:
            created = await ResearchRepository(session).create_run(
                question="Who wins the race?", configuration={}
            )
            run_id = created.id

        async def attempt() -> ResearchRun | TransitionConflict:
            async with maker() as session:
                try:
                    return await ResearchRepository(session).apply_transition(
                        run_id, "CREATED", 1, RunEvent.START_PLANNING
                    )
                except TransitionConflict as exc:
                    return exc

        results = await asyncio.gather(attempt(), attempt())
        winners = [item for item in results if isinstance(item, ResearchRun)]
        conflicts = [item for item in results if isinstance(item, TransitionConflict)]
        assert len(winners) == 1
        assert len(conflicts) == 1
        async with maker() as session:
            assert await ResearchRepository(session).count_events(run_id) == 1
    finally:
        await engine.dispose()


def test_failed_second_commit_rolls_back_its_evidence() -> None:
    _upgrade()
    asyncio.run(_rollback_second_commit())


async def _rollback_second_commit() -> None:
    engine = create_engine()
    try:
        maker = create_sessionmaker(engine)
        async with maker() as session:
            repo = ResearchRepository(session)
            run_id, task_id = await _run_and_task(repo)
            await repo.commit_task_success(
                run_id=run_id,
                task_id=task_id,
                output={"accepted": 2},
                sources=[_source("https://example.org/a", "https://example.org/a")],
                evidence=[_evidence(0, "first"), _evidence(0, "second")],
            )
        async with maker() as session:
            repo = ResearchRepository(session)
            await repo.create_task(
                run_id=run_id,
                task_id="research-2",
                task_type="research",
                title="More",
                question="What else?",
                dependencies=["research-1"],
                assigned_worker="researcher",
            )
            async with session.begin():
                second = await repo.get_task(run_id, "research-2")
                assert second is not None
                second.status = "running"
                second.attempt_count = 1
            await repo.commit_task_success(
                run_id=run_id,
                task_id="research-2",
                output={"accepted": 1},
                sources=[
                    _source("https://example.org/b", "https://example.org/b"),
                    _source("https://example.org/dup", "https://example.org/a"),
                ],
                evidence=[_evidence(0, "from b"), _evidence(1, "from reused a")],
            )
        async with maker() as session:
            repo = ResearchRepository(session)
            sources = await repo.list_sources(run_id)
            evidence = await repo.list_evidence(run_id)
            assert {source.canonical_url for source in sources} == {
                "https://example.org/a",
                "https://example.org/b",
            }
            assert len(evidence) == 4
            reused = next(source for source in sources if source.canonical_url == "https://example.org/a")
            assert any(item.source_id == reused.id and item.claim == "from reused a" for item in evidence)
    finally:
        await engine.dispose()


def test_tool_idempotency_key_returns_the_stored_response() -> None:
    _upgrade()
    asyncio.run(_tool_idempotency())


async def _tool_idempotency() -> None:
    engine = create_engine()
    try:
        maker = create_sessionmaker(engine)
        async with maker() as session:
            repo = ResearchRepository(session)
            run_id, task_id = await _run_and_task(repo)
            key = f"{run_id}:{task_id}:1:web_search:hash"
            first = await repo.commit_tool_result(
                run_id=run_id,
                task_id=task_id,
                attempt=1,
                tool_name="web_search",
                idempotency_key=key,
                request={"query": "replay"},
                response={"hits": 1},
            )
            second = await repo.commit_tool_result(
                run_id=run_id,
                task_id=task_id,
                attempt=1,
                tool_name="web_search",
                idempotency_key=key,
                request={"query": "replay"},
                response={"hits": 99},
            )
            assert second.id == first.id
            assert second.response_json == {"hits": 1}
            assert await repo.count_tool_calls(key) == 1
    finally:
        await engine.dispose()


def test_completed_task_survives_a_new_session() -> None:
    _upgrade()
    asyncio.run(_completed_task_survives())


async def _completed_task_survives() -> None:
    engine = create_engine()
    maker: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        async with maker() as session:
            repo = ResearchRepository(session)
            run_id, task_id = await _run_and_task(repo)
            await repo.commit_task_success(
                run_id=run_id,
                task_id=task_id,
                output={"accepted": 2},
                sources=[_source("https://example.org/c")],
                evidence=[_evidence(0, "kept")],
            )
        async with maker() as session:
            task = await ResearchRepository(session).get_task(run_id, task_id)
            assert task is not None
            assert task.status == "completed"
            assert task.output_json == {"accepted": 2}
            stored = await session.scalar(
                select(func.count()).select_from(Evidence).where(Evidence.run_id == run_id)
            )
            assert stored == 1
    finally:
        await engine.dispose()
