"""Per-run model selection persists in Postgres and reaches OpenAI in live mode."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import httpx
from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.agents.providers import LiveResearchProvider
from app.agents.providers.live_llm import LiveLlm
from app.core.config import load_settings
from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.graph import build_graph
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.worker import _drive
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_KEY = "sk-test-not-real"
_QUESTION = "How do episodic, semantic, and hierarchical memory architectures compare?"


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _live_settings(default_model: str = "gpt-4o-mini"):
    return load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": default_model,
        }
    )


def test_create_run_persists_model_and_rejects_invalid_model() -> None:
    _upgrade()
    try:
        asyncio.run(_api_persistence())
    finally:
        asyncio.run(_close_pool())


async def _api_persistence() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        created = await client.post(
            "/api/runs",
            json={
                "question": _QUESTION,
                "config": {
                    "depth": "survey",
                    "sources": "primary",
                    "budget": "standard",
                    "model": "gpt-4.1",
                },
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["config"]["model"] == "gpt-4.1"
        run_id = body["id"]

        fetched = await client.get(f"/api/runs/{run_id}")
        assert fetched.status_code == 200
        assert fetched.json()["config"]["model"] == "gpt-4.1"

        rejected = await client.post(
            "/api/runs",
            json={
                "question": _QUESTION,
                "config": {
                    "depth": "survey",
                    "sources": "primary",
                    "budget": "standard",
                    "model": "invalid-model",
                },
            },
        )
        assert rejected.status_code == 422

    maker = get_sessionmaker()
    async with maker() as session:
        stored = await ResearchRepository(session).get_run(
            __import__("uuid").UUID(run_id)
        )
        assert stored.llm_model == "gpt-4.1"


def test_selected_model_flows_through_plan_critic_and_synthesis(monkeypatch) -> None:
    _upgrade()
    try:
        asyncio.run(_live_pipeline(monkeypatch))
    finally:
        asyncio.run(_close_pool())


async def _live_pipeline(monkeypatch) -> None:
    seen_models: list[str] = []
    source_holder: dict[str, str] = {}

    def make_provider(*, model: str | None = None):
        settings = _live_settings("gpt-4o-mini")

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            seen_models.append(str(body["model"]))
            system_text = body["messages"][0]["content"]
            if "supervisor" in system_text.lower() or "research tasks" in system_text.lower():
                payload: dict[str, object] = {
                    "tasks": [
                        {
                            "id": f"research-{idx}",
                            "task_type": "research",
                            "title": f"Task {idx}",
                            "question": _QUESTION,
                            "dependencies": [] if idx == 1 else [f"research-{idx - 1}"],
                            "expected_evidence": "cited passage",
                            "assigned_role": "researcher",
                        }
                        for idx in range(1, 4)
                    ]
                    + [
                        {
                            "id": "critic",
                            "task_type": "critic",
                            "title": "Check evidence",
                            "question": _QUESTION,
                            "dependencies": ["research-1", "research-2", "research-3"],
                            "expected_evidence": "citation check",
                            "assigned_role": "critic",
                        },
                        {
                            "id": "synthesis",
                            "task_type": "synthesis",
                            "title": "Write report",
                            "question": _QUESTION,
                            "dependencies": ["critic"],
                            "expected_evidence": "cited report",
                            "assigned_role": "synthesizer",
                        },
                    ]
                }
            elif "semantic_support" in body["messages"][-1]["content"]:
                payload = {
                    "semantic_support": "supports",
                    "confidence_label": "model_estimated",
                }
            else:
                sid = source_holder["id"]
                mark = "{{" + sid + "}}"
                payload = {
                    "title": "Memory Architecture Comparison",
                    "summary": f"Hierarchical and episodic memories offer complementary trade-offs {mark}.",
                    "sections": [
                        {"id": "summary", "heading": "Executive summary", "paragraphs": [f"Hierarchical and episodic memories offer complementary trade-offs {mark}."]},
                        {"id": "findings", "heading": "Findings", "items": [f"Tiered memory reduces retrieval cost {mark}."]},
                        {"id": "evidence", "heading": "Evidence", "paragraphs": [f"Stored passages document replay and memory behavior {mark}."]},
                        {"id": "conflict", "heading": "Disagreements and uncertainties", "paragraphs": ["No major conflicts found."]},
                        {"id": "limits", "heading": "Limitations", "items": ["Evaluated on stored sources only."]},
                        {"id": "sources", "heading": "Sources", "items": [f"Primary Source {mark}"]},
                    ],
                    "limitations": ["Evaluated on stored sources only."],
                }
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": json.dumps(payload)}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 20},
                },
            )

        provider = LiveResearchProvider(settings, model=model)
        provider._llm = LiveLlm(settings, transport=httpx.MockTransport(handler), model=model)
        return provider

    monkeypatch.setattr("app.agents.supervisor.get_provider", make_provider)
    monkeypatch.setattr("app.agents.critic.get_provider", make_provider)
    monkeypatch.setattr("app.agents.synthesizer.get_provider", make_provider)

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question=_QUESTION,
            configuration={
                "depth": "survey",
                "sources": "primary",
                "budget": "standard",
                "model": "gpt-4.1",
            },
            llm_model="gpt-4.1",
        )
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
        # Research runs in demo mode so no external search socket opens.
        await run_research(session, run_id)
        await critique(session, run_id)
        assert await repo.submit_for_approval(run_id) is not None
        await repo.approve_run(run_id, "ok")
        evidence = await repo.list_evidence(run_id)
        supported = next(item for item in evidence if item.support_status == "supported")
        source_holder["id"] = str(supported.source_id)

    monkeypatch.setenv("AXIOM_DEMO_MODE", "false")
    monkeypatch.setenv("LLM_API_KEY", _KEY)
    monkeypatch.setenv("SEARCH_API_KEY", "tvly-test-not-real")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("SEARCH_PROVIDER", "tavily")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o-mini")

    async with open_checkpointer() as saver:
        graph = build_graph(saver)
        await _drive(saver, graph, str(run_id))

    assert seen_models == ["gpt-4.1", "gpt-4.1", "gpt-4.1"]

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        report = (await client.get(f"/api/runs/{run_id}/report")).json()
        download = await client.get(f"/api/runs/{run_id}/report/download")
    assert download.status_code == 200
    assert report["citationCoverage"]["cited"] > 0
    assert report["citationCoverage"]["cited"] <= report["citationCoverage"]["claims"]
    for item in report["outline"]:
        assert any(
            block["type"] == "heading" and block.get("id") == item["id"]
            for block in report["blocks"]
        )
        assert f"## {item['label']}" in download.text
