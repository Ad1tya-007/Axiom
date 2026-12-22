"""Research scheduling against Postgres and the demo provider."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app.agents.providers.demo import CORPUS
from app.agents.researcher import research_task, system_prompt
from app.domain.budgets import Budget, ErrorClass
from app.domain.schemas import RunConfig
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.scheduler import research_pass
from app.persistence import session as session_module
from app.persistence.models import Evidence, ResearchRun, ResearchTask
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import present_graph
from app.tools.gateway import ToolError, ToolGateway

BACKEND = Path(__file__).resolve().parents[2]
QUESTION = "How does Postgres replay a WAL record after a crash?"


def _database_host() -> str | None:
    raw = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://axiom:axiom@localhost:5432/axiom",
    )
    return urlsplit(raw.replace("postgresql+asyncpg", "postgresql", 1)).hostname


@pytest.fixture(autouse=True)
def _demo_research_does_not_resolve_provider_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo mode stays on fixtures. Resolving any other host fails the test."""

    monkeypatch.setenv("AXIOM_DEMO_MODE", "true")
    allowed = {"localhost", "127.0.0.1", "::1"}
    host = _database_host()
    if host:
        allowed.add(host)
    original = socket.getaddrinfo

    def guarded(host_arg: object, port: object, *args: object, **kwargs: object) -> object:
        name = host_arg.decode() if isinstance(host_arg, bytes) else str(host_arg)
        if name not in allowed:
            raise AssertionError(f"demo research resolved {name}")
        return original(host_arg, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _config(depth: str, budget: str = "tight") -> dict[str, object]:
    return {"depth": depth, "sources": "primary", "budget": budget}


class _Stopped(Exception):
    pass


def test_survey_research_finishes_inside_the_tool_cap() -> None:
    _upgrade()
    asyncio.run(_survey())


async def _survey() -> None:
    try:
        await _survey_body()
    finally:
        await _close_pool()


async def _survey_body() -> None:
    run_id = await _planned("survey")
    maker = get_sessionmaker()
    async with maker() as session:
        await run_research(session, run_id)
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        evidence = await repo.list_evidence(run_id)
        sources = await repo.list_sources(run_id)
        graph = present_graph(run, tasks, sources, evidence)
    research = [task for task in tasks if task.task_type == "research"]
    assert len(research) == 3
    assert all(task.status == "completed" for task in research)
    assert all(task.attempt_count >= 1 for task in research)
    assert {task.status for task in tasks if task.task_type == "critic"} == {"queued"}
    assert {task.status for task in tasks if task.task_type == "synthesis"} == {"queued"}
    assert 0 < run.tool_call_count <= 12
    assert len(sources) >= len(research)
    assert len(sources) >= 4
    by_task: dict[str, list[Evidence]] = {}
    for item in evidence:
        by_task.setdefault(item.task_id, []).append(item)
    for task in research:
        proofs = by_task[task.id]
        assert proofs
        assert task.output_json is not None
        messages = task.output_json["messages"]
        assert messages[0] == {"role": "system", "content": system_prompt()}
        assert messages[1]["role"] == "user"
        assert messages[2]["role"] == "tool"
        assert messages[2]["content"] != messages[0]["content"]
        for proof in proofs:
            assert _from_fixture(proof.passage)
            assert proof.support_status == "supported"
            matched = [source for source in sources if source.id == proof.source_id]
            assert matched
            assert matched[0].excerpt == proof.passage
            assert matched[0].fetch_status == "ok"
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert nodes["supervisor"]["state"] == "completed"
    for task in research:
        node = nodes[task.id]
        assert node["state"] == "completed"
        assert node["attempt"] >= 1
        assert node["output"] is not None
        assert node["sources"]
        for source in node["sources"]:
            assert set(source) >= {"title", "domain", "url", "publisher", "retrievedAt", "excerpt"}


def test_deep_run_never_runs_more_than_three_research_tasks() -> None:
    _upgrade()
    asyncio.run(_deep())


async def _deep() -> None:
    try:
        await _deep_body()
    finally:
        await _close_pool()


async def _deep_body() -> None:
    run_id = await _planned("deep", budget="standard")
    maker = get_sessionmaker()
    observed: list[int] = []
    async with maker() as session:
        repo = ResearchRepository(session)
        async with session.begin():
            for task in await repo.list_tasks(run_id):
                if task.task_type == "research":
                    task.dependencies = []
                    task.status = "ready"
        await run_research(session, run_id, concurrency=observed)
        tasks = await repo.list_tasks(run_id)
    research = [task for task in tasks if task.task_type == "research"]
    assert len(research) == 6
    assert all(task.status == "completed" for task in research)
    assert observed
    assert max(observed) <= 3
    assert 3 in observed


def test_restart_keeps_the_completed_task() -> None:
    _upgrade()
    asyncio.run(_restart())


async def _restart() -> None:
    try:
        await _restart_body()
    finally:
        await _close_pool()


async def _restart_body() -> None:
    run_id = await _planned("survey")

    async def stop(claimed: ResearchTask, tasks: list[ResearchTask]) -> None:
        completed = [task for task in tasks if task.task_type == "research" and task.status == "completed"]
        if completed and claimed.status == "running":
            raise _Stopped()

    maker = get_sessionmaker()
    async with maker() as session:
        try:
            await run_research(session, run_id, on_claimed=stop)
        except _Stopped:
            pass
        repo = ResearchRepository(session)
        tasks = await repo.list_tasks(run_id)
        done = [task for task in tasks if task.status == "completed" and task.task_type == "research"]
        running = [task for task in tasks if task.status == "running" and task.task_type == "research"]
        assert len(done) == 1
        assert len(running) == 1
        saved_output = json.dumps(done[0].output_json, sort_keys=True)
        saved_attempt = done[0].attempt_count
        assert saved_attempt >= 1
        assert await research_pass(session, run_id=run_id) is False
        again = await repo.get_task(run_id, done[0].id)
        assert again is not None
        assert again.attempt_count == saved_attempt
        assert json.dumps(again.output_json, sort_keys=True) == saved_output


def test_research_task_fetches_multiple_distinct_sources() -> None:
    _upgrade()
    asyncio.run(_multi_source())


async def _multi_source() -> None:
    try:
        await _multi_source_body()
    finally:
        await _close_pool()


async def _multi_source_body() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question="multi source",
            configuration={"depth": "standard", "sources": "mixed", "budget": "standard"},
        )
        run_id = run.id
        await repo.create_task(
            run_id=run_id,
            task_id="research-1",
            task_type="research",
            title="Multi",
            question="What do the notes say?",
            dependencies=[],
            assigned_worker="researcher",
        )
        async with session.begin():
            stored_run = await session.get(ResearchRun, run_id)
            assert stored_run is not None
            stored_run.status = "RUNNING"
            stored_run.current_phase = "Research"
            task = await session.get(ResearchTask, ("research-1", run_id))
            assert task is not None
            task.status = "running"
            task.attempt_count = 1
        task = await repo.get_task(run_id, "research-1")
        assert task is not None
        budget = Budget.from_config(
            RunConfig.model_validate(
                {"depth": "standard", "sources": "mixed", "budget": "standard"}
            ),
            started_at=datetime.now(timezone.utc),
        )
        seen_search: dict[str, object] = {}

        def search(payload: object) -> list[dict[str, str]]:
            seen_search.update(payload if isinstance(payload, dict) else {})
            return [
                {
                    "title": "One",
                    "url": "https://example.org/one",
                    "snippet": "passage one",
                    "domain": "example.org",
                },
                {
                    "title": "One duplicate",
                    "url": "https://example.org/one/",
                    "snippet": "duplicate",
                    "domain": "example.org",
                },
                {
                    "title": "Two",
                    "url": "https://example.org/two",
                    "snippet": "passage two",
                    "domain": "example.org",
                },
                {
                    "title": "Three",
                    "url": "https://example.org/three",
                    "snippet": "passage three",
                    "domain": "example.org",
                },
            ]

        def fetch(payload: object) -> dict[str, str]:
            url = payload["url"] if isinstance(payload, dict) else str(payload)
            return {
                "title": url,
                "canonical_url": url,
                "text": f"Fetched text for {url}",
                "content_hash": url,
                "fetch_status": "ok",
            }

        gateway = ToolGateway(session, budget, tools={"web_search": search, "fetch_page": fetch})
        await research_task(gateway, repo, task, run_id=run_id, attempt=1, remaining_tasks=1)
        sources = await repo.list_sources(run_id)
        evidence = await repo.list_evidence(run_id)
    assert seen_search.get("max_results", 0) >= 2
    assert seen_search.get("sources") == "mixed"
    assert len(sources) == 3
    assert len({source.url.rstrip("/") for source in sources}) == 3
    assert len(evidence) == 3


def test_blocked_fetch_stores_snippet_only() -> None:
    _upgrade()
    asyncio.run(_snippet())


async def _snippet() -> None:
    try:
        await _snippet_body()
    finally:
        await _close_pool()


async def _snippet_body() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question="blocked page", configuration=_config("survey"))
        run_id = run.id
        await repo.create_task(
            run_id=run_id,
            task_id="research-1",
            task_type="research",
            title="Blocked",
            question="What does the snippet say?",
            dependencies=[],
            assigned_worker="researcher",
        )
        async with session.begin():
            stored_run = await session.get(ResearchRun, run_id)
            assert stored_run is not None
            stored_run.status = "RUNNING"
            stored_run.current_phase = "Research"
            task = await session.get(ResearchTask, ("research-1", run_id))
            assert task is not None
            task.status = "running"
            task.attempt_count = 1
        task = await repo.get_task(run_id, "research-1")
        assert task is not None
        budget = Budget.from_config(
            RunConfig.model_validate(_config("survey")),
            started_at=datetime.now(timezone.utc),
        )

        def search(_payload: object) -> list[dict[str, str]]:
            return [
                {
                    "title": "Notes",
                    "url": "https://example.org/blocked-page",
                    "snippet": "only a snippet",
                    "domain": "example.org",
                }
            ]

        def fetch(_payload: object) -> dict[str, str]:
            raise ToolError("blocked", ErrorClass.PERMANENT)

        gateway = ToolGateway(session, budget, tools={"web_search": search, "fetch_page": fetch})
        output = await research_task(gateway, repo, task, run_id=run_id, attempt=1)
        evidence = await repo.list_evidence(run_id)
    assert len(evidence) == 1
    assert evidence[0].support_status == "snippet_only"
    assert evidence[0].passage == "only a snippet"
    assert "snippet" in str(output["summary"]).lower()


def test_iteration_twelve_fails_the_run() -> None:
    _upgrade()
    asyncio.run(_iterations())


async def _iterations() -> None:
    try:
        await _iterations_body()
    finally:
        await _close_pool()


async def _iterations_body() -> None:
    run_id = await _planned("survey")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        await repo.set_counters(run_id, iterations=12, tool_calls=0)
        assert await research_pass(session, run_id=run_id) is False
        run = await repo.get_run(run_id)
    assert run.status == "FAILED"
    assert "iteration" in (run.error_summary or "").lower()


async def _planned(depth: str, budget: str = "tight") -> uuid.UUID:
    maker = get_sessionmaker()
    configuration = _config(depth, budget)
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question=QUESTION, configuration=configuration)
        run_id = run.id
        claimed = await repo.claim_created(run_id)
        assert claimed is not None
        await plan_claimed(
            session,
            claimed.id,
            claimed.version,
            claimed.question,
            dict(claimed.configuration),
        )
    return run_id


def _from_fixture(passage: str) -> bool:
    for document in CORPUS:
        if passage and (passage in document.text or document.text in passage or passage in document.snippet):
            return True
    return False
