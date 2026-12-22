"""After the critic, a live report moves through approval to COMPLETED."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path

import httpx
from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.agents.providers.live_llm import LiveLlm
from app.main import app
from app.core.config import load_settings
from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.graph import build_graph
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.worker import _drive
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}
_KEY = "sk-test-not-real"
QUESTION = (
    "How effective is multi-agent collaboration compared to single-agent "
    "architectures for solving complex reasoning tasks, and what are the "
    "trade-offs in accuracy, cost, and latency?"
)


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _cite(source_id: str) -> str:
    return "{{" + source_id + "}}"


def _settings() -> object:
    return load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )


def _openai(payloads: list[object]) -> tuple[LiveLlm, dict[str, int]]:
    bodies = [item if isinstance(item, str) else json.dumps(item) for item in payloads]
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        assert request.url.host == "api.openai.com"
        assert _KEY.encode() not in request.content
        index = min(state["calls"] - 1, len(bodies) - 1)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": bodies[index]}}],
                "usage": {"prompt_tokens": 10846, "completion_tokens": 400},
            },
        )

    return LiveLlm(_settings(), transport=httpx.MockTransport(handler)), state


def _valid(source_id: str) -> dict[str, object]:
    mark = _cite(source_id)
    paragraph = f"The stored evidence supports a cautious comparison. {mark}"
    return {
        "title": "Multi-agent trade-offs",
        "summary": paragraph,
        "markdown": f"# Multi-agent trade-offs\n\n{paragraph}\n",
        "blocks": [{"type": "paragraph", "text": paragraph}],
        "limitations": [],
    }


async def _approved_after_critic() -> tuple[object, str]:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question=QUESTION, configuration=_CONFIG)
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
        await run_research(session, run_id)
        await critique(session, run_id)
        assert await repo.submit_for_approval(run_id) is not None
        await repo.approve_run(run_id, "ok")
        evidence = await repo.list_evidence(run_id)
        supported = next(item for item in evidence if item.support_status == "supported")
        return run_id, str(supported.source_id)


async def _tick(run_id: object) -> None:
    async with open_checkpointer() as saver:
        graph = build_graph(saver)
        await _drive(saver, graph, str(run_id))


def test_worker_synthesizes_a_live_report_after_approval(monkeypatch) -> None:
    _upgrade()
    try:
        asyncio.run(_synthesize(monkeypatch))
    finally:
        asyncio.run(_close_pool())


def _live_env(monkeypatch) -> None:
    monkeypatch.setenv("AXIOM_DEMO_MODE", "false")
    monkeypatch.setenv("LLM_API_KEY", _KEY)
    monkeypatch.setenv("SEARCH_API_KEY", "tvly-test-not-real")
    monkeypatch.setenv("LLM_PROVIDER", "openai")


async def _synthesize(monkeypatch) -> None:
    run_id, source_id = await _approved_after_critic()
    _live_env(monkeypatch)
    provider, state = _openai(
        [
            {"title": "Trade-offs", "summary": "See below."},
            _valid(source_id),
        ]
    )
    monkeypatch.setattr("app.agents.synthesizer.get_provider", lambda: provider)
    await _tick(run_id)
    assert state["calls"] == 2
    calls_after = state["calls"]
    await _tick(run_id)
    assert state["calls"] == calls_after

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        stored = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "COMPLETED"
    assert stored.final_report_id is not None
    assert stored.error_summary is None
    synthesis = next(task for task in tasks if task.task_type == "synthesis")
    assert synthesis.status == "completed"
    assert synthesis.attempt_count >= 1
    critic = next(task for task in tasks if task.task_type == "critic")
    assert critic.status == "completed"


def test_sectioned_live_report_downloads_after_approval(monkeypatch) -> None:
    _upgrade()
    try:
        asyncio.run(_sections(monkeypatch))
    finally:
        asyncio.run(_close_pool())


async def _sections(monkeypatch) -> None:
    run_id, source_id = await _approved_after_critic()
    _live_env(monkeypatch)
    mark = _cite(source_id)
    provider, state = _openai(
        [
            {
                "title": "Autonomy and compounding error",
                "summary": "Increasing autonomy does not reliably improve performance.",
                "sections": [
                    {
                        "id": "findings",
                        "heading": "Findings",
                        "content": (
                            "Single-agent gains often track extra inference-time compute. " + mark
                        ),
                    },
                    {
                        "id": "conflict",
                        "title": "Contradictory findings",
                        "paragraphs": ["Some fixed-role multi-agent setups still help. " + mark],
                    },
                ],
                "limitations": ["The evidence is uneven across tasks."],
            }
        ]
    )
    monkeypatch.setattr("app.agents.synthesizer.get_provider", lambda: provider)
    await _tick(run_id)
    assert state["calls"] == 1

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        stored = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "COMPLETED"
    synthesis = next(task for task in tasks if task.task_type == "synthesis")
    assert synthesis.status == "completed"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        report = (await client.get(f"/api/runs/{run_id}/report")).json()
        download = await client.get(f"/api/runs/{run_id}/report/download")
    assert download.status_code == 200
    assert "text/markdown" in download.headers["content-type"]
    assert any(item["id"] == source_id for item in report["sources"])
    assert f"[1]({report['sources'][0]['url']})" in download.text
    assert "## References" in download.text
    assert _cite(source_id) not in download.text
    assert "Findings" in download.text


def test_unrecoverable_live_report_does_not_call_openai_again(monkeypatch) -> None:
    _upgrade()
    try:
        asyncio.run(_fail(monkeypatch))
    finally:
        asyncio.run(_close_pool())


async def _fail(monkeypatch) -> None:
    run_id, _source_id = await _approved_after_critic()
    _live_env(monkeypatch)
    provider, state = _openai(
        [
            {"title": "Trade-offs", "summary": "See below."},
            {"title": "Still incomplete", "summary": "No body."},
        ]
    )
    monkeypatch.setattr("app.agents.synthesizer.get_provider", lambda: provider)
    await _tick(run_id)
    assert state["calls"] == 2
    await _tick(run_id)
    assert state["calls"] == 2
    maker = get_sessionmaker()
    async with maker() as session:
        stored = await ResearchRepository(session).get_run(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "FAILED"
    summary = stored.error_summary or ""
    assert summary.startswith("citation validation failed:")
    assert "input_value" not in summary
    assert _KEY not in summary
    assert "Trade-offs" not in summary


def test_provider_timeout_fails_synthesis_without_citation_validation_prefix(monkeypatch) -> None:
    _upgrade()
    try:
        asyncio.run(_timeout_fail(monkeypatch))
    finally:
        asyncio.run(_close_pool())


async def _timeout_fail(monkeypatch) -> None:
    run_id, _source_id = await _approved_after_critic()
    _live_env(monkeypatch)
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        raise httpx.ReadTimeout("", request=request)

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.agents.synthesizer.get_provider", lambda: provider)
    await _tick(run_id)
    assert state["calls"] == 2
    await _tick(run_id)
    assert state["calls"] == 2
    maker = get_sessionmaker()
    async with maker() as session:
        stored = await ResearchRepository(session).get_run(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "FAILED"
    assert stored.final_report_id is None
    summary = stored.error_summary or ""
    assert summary == "synthesis failed: openai request timed out after 120s"
    assert "citation validation failed" not in summary
    assert _KEY not in summary


def test_repeated_worker_exception_fails_the_run_without_the_payload(monkeypatch, caplog) -> None:
    _upgrade()
    try:
        asyncio.run(_explode(monkeypatch, caplog))
    finally:
        asyncio.run(_close_pool())


async def _explode(monkeypatch, caplog) -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        from app.persistence.models import ResearchRun

        repo = ResearchRepository(session)
        run = await repo.create_run(question="boom", configuration=_CONFIG)
        run_id = run.id
        async with session.begin():
            stored = await session.get(ResearchRun, run_id)
            assert stored is not None
            stored.status = "SYNTHESIZING"
            stored.current_phase = "Synthesizing"

    def explode(*_args, **_kwargs):
        raise RuntimeError('sk-test-not-real {"title": "secret payload"}')

    monkeypatch.setattr("app.orchestration.graph.write_report", explode)
    with caplog.at_level(logging.ERROR, logger="axiom.worker"):
        await _tick(run_id)
        await _tick(run_id)
        await _tick(run_id)
    async with maker() as session:
        stored = await ResearchRepository(session).get_run(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "FAILED"
    summary = stored.error_summary or ""
    assert "worker stopped" in summary.lower() or "repeated error" in summary.lower()
    assert _KEY not in summary
    assert "secret payload" not in summary
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "worker tick failed:" in logged
    assert "RuntimeError" in logged
    assert _KEY not in logged
    assert "secret payload" not in logged


def test_worker_repairs_placeholder_and_canonicalizes_aliases_end_to_end(monkeypatch) -> None:
    _upgrade()
    try:
        asyncio.run(_repair_and_canonicalize(monkeypatch))
    finally:
        asyncio.run(_close_pool())


async def _repair_and_canonicalize(monkeypatch) -> None:
    run_id, source_id = await _approved_after_critic()
    _live_env(monkeypatch)
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        sources = await repo.list_sources(run_id)
        evidence = await repo.list_evidence(run_id)
        if session.in_transaction():
            await session.commit()
    source = next(item for item in sources if str(item.id) == source_id)
    ev = next(item for item in evidence if str(item.source_id) == source_id)
    prompts: list[str] = []
    payloads = [
        {
            "title": "Self-Evaluation in LLM Agents",
            "summary": "Agents systematically overestimate task completion {{sourceId}}.",
            "sections": [
                {
                    "id": "findings",
                    "heading": "Findings",
                    "content": "External verifiers improve accuracy {{sourceId}}.",
                },
                {
                    "id": "sources",
                    "heading": "Sources",
                    "items": [f"{source.title} {{{{sourceId}}}}"],
                },
            ],
            "limitations": [],
        },
        {
            "title": "Self-Evaluation in LLM Agents",
            "summary": f"Agents systematically overestimate task completion {{{{{source_id[:8]}}}}}.",
            "sections": [
                {
                    "id": "findings",
                    "heading": "Findings",
                    "blocks": [
                        {
                            "type": "paragraph",
                            "text": f"Evidence ID and URL aliases resolve {{{{{ev.id}}}}} and {{{{{source.url}}}}}.",
                            "citations": [{"sourceId": source_id.upper()}],
                        }
                    ],
                },
                {
                    "id": "sources",
                    "heading": "Sources",
                    "items": [{"title": source.title, "sourceId": source_id}],
                },
            ],
            "limitations": [],
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(request.content.decode("utf-8"))
        index = min(len(prompts) - 1, len(payloads) - 1)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(payloads[index])}}],
                "usage": {"prompt_tokens": 5000, "completion_tokens": 300},
            },
        )

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.agents.synthesizer.get_provider", lambda: provider)
    await _tick(run_id)
    assert len(prompts) == 2
    assert "{{sourceId}}" not in prompts[0]
    assert "unknown citation sourceId" in prompts[1]
    assert _cite(source_id) in prompts[1]

    async with maker() as session:
        stored = await ResearchRepository(session).get_run(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "COMPLETED"
    assert stored.error_summary is None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        report = (await client.get(f"/api/runs/{run_id}/report")).json()
        download = await client.get(f"/api/runs/{run_id}/report/download")
    assert download.status_code == 200
    assert _cite(source_id) in report["summary"]
    assert _cite(source_id) not in download.text
    cited_index = next(
        index
        for index, item in enumerate(report["sources"], start=1)
        if item["id"] == source_id
    )
    assert f"[{cited_index}]({source.url})" in download.text
    assert "## References" in download.text
    assert "{{sourceId}}" not in download.text
    assert str(ev.id) not in download.text
    assert f"{{{{{source.url}}}}}" not in download.text
    assert any(item["id"] == source_id for item in report["sources"])
