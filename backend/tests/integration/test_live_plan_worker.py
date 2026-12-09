"""The worker leaves planning when OpenAI returns an exact standard plan."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import httpx

from app.agents.providers.live_llm import LiveLlm
from app.core.config import load_settings
from app.orchestration.graph import plan_node
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import present_graph

BACKEND = Path(__file__).resolve().parents[2]
QUESTION = (
    "How effective is multi-agent collaboration compared to single-agent "
    "architectures for solving complex reasoning tasks, and what are the "
    "trade-offs in accuracy, cost, and latency?"
)
_KEY = "sk-test-not-real"


def _payload() -> dict[str, object]:
    def research(index: int, dependencies: list[str]) -> dict[str, object]:
        return {
            "id": f"research-{index}",
            "task_type": "research",
            "title": f"research-{index}",
            "question": "What is known about this part?",
            "expected_evidence": "a cited source",
            "assigned_role": "researcher",
            "dependencies": dependencies,
        }

    return {
        "tasks": [
            research(1, []),
            research(2, ["research-1"]),
            research(3, ["research-1"]),
            research(4, ["research-2", "research-3"]),
        ]
    }


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_worker_plan_node_accepts_exact_openai_json_and_leaves_planning(monkeypatch) -> None:
    _upgrade()
    content = json.dumps(_payload())
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.url.host == "api.openai.com"
        assert _KEY.encode() not in request.content
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )
    llm = LiveLlm(settings, transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.agents.supervisor.get_provider", lambda: llm)
    try:
        asyncio.run(_drive())
    finally:
        asyncio.run(_close_pool())
    assert calls["n"] == 1


async def _drive() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        run = await ResearchRepository(session).create_run(
            question=QUESTION,
            configuration={"depth": "standard", "sources": "mixed", "budget": "standard"},
        )
        run_id = run.id
    position = await plan_node({"run_id": str(run_id), "completed_ids": [], "phase": "plan"})
    assert position["phase"] == "research"

    async with maker() as session:
        repo = ResearchRepository(session)
        stored = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        if session.in_transaction():
            await session.commit()
    assert stored.status == "RUNNING"
    assert stored.error_summary is None
    research = [task for task in tasks if task.task_type == "research"]
    critics = [task for task in tasks if task.task_type == "critic"]
    syntheses = [task for task in tasks if task.task_type == "synthesis"]
    assert len(research) == 4
    assert len(critics) == 1
    assert len(syntheses) == 1
    assert set(critics[0].dependencies) == {task.id for task in research}
    assert syntheses[0].dependencies == ["critic"]
    graph = present_graph(stored, tasks, [], [])
    edges = {(edge["source"], edge["target"]) for edge in graph["edges"]}
    for task in research:
        assert (task.id, "critic") in edges
    assert ("critic", "synthesis") in edges
    assert stored.question == QUESTION
