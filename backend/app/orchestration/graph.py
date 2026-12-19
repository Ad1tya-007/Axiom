"""Orchestration graph. Each node checkpoints. Task outputs stay in the app tables."""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.critic import critique
from app.agents.synthesizer import write_report
from app.evaluation.runner import auto_approve_enabled
from app.orchestration.coordinator import plan_claimed
from app.orchestration.scheduler import research_pass
from app.observability.tracing import span
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker


class SchedulerState(TypedDict):
    run_id: str
    completed_ids: list[str]
    phase: str


def build_graph(checkpointer: object):
    graph = StateGraph(SchedulerState)
    graph.add_node("plan", plan_node)
    graph.add_node("research", research_node)
    graph.add_node("gate", gate_node)
    graph.add_node("synthesize", synthesize_node)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", _route, _destinations())
    graph.add_conditional_edges("research", _route, _destinations())
    graph.add_conditional_edges("gate", _route, _destinations())
    graph.add_edge("synthesize", END)
    return graph.compile(checkpointer=checkpointer)


def _destinations() -> dict[str, str]:
    return {
        "plan": "plan",
        "research": "research",
        "gate": "gate",
        "synthesize": "synthesize",
        "done": END,
    }


def _route(state: SchedulerState) -> str:
    return state.get("phase") or "done"


async def plan_node(state: SchedulerState) -> dict[str, object]:
    run_id = uuid.UUID(state["run_id"])
    with span("node.plan", run_id=str(run_id)):
        maker = get_sessionmaker()
        async with maker() as session:
            repo = ResearchRepository(session)
            run = await repo.get_run(run_id)
            if run.status == "CREATED":
                if session.in_transaction():
                    await session.commit()
                claimed = await repo.claim_created(run_id)
                if claimed is not None:
                    await plan_claimed(
                        session,
                        claimed.id,
                        claimed.version,
                        claimed.question,
                        _run_configuration(claimed),
                    )
            elif run.status == "PLANNING":
                tasks = await repo.list_tasks(run_id)
                if not tasks:
                    if session.in_transaction():
                        await session.commit()
                    await plan_claimed(
                        session,
                        run.id,
                        run.version,
                        run.question,
                        _run_configuration(run),
                    )
            return await _position(repo, run_id)


async def research_node(state: SchedulerState) -> dict[str, object]:
    run_id = uuid.UUID(state["run_id"])
    with span("node.research", run_id=str(run_id)):
        await _hold_if_requested(state["completed_ids"])
        maker = get_sessionmaker()
        async with maker() as session:
            repo = ResearchRepository(session)
            await research_pass(session, run_id=run_id)
            if session.in_transaction():
                await session.commit()
            return await _position(repo, run_id)


async def gate_node(state: SchedulerState) -> dict[str, object]:
    run_id = uuid.UUID(state["run_id"])
    with span("node.gate", run_id=str(run_id)):
        maker = get_sessionmaker()
        async with maker() as session:
            repo = ResearchRepository(session)
            tasks = await repo.list_tasks(run_id)
            research = [task for task in tasks if task.task_type == "research"]
            critic = next((task for task in tasks if task.task_type == "critic"), None)
            ready = bool(research) and critic is not None and critic.status != "completed"
            ready = ready and all(task.status in {"completed", "failed"} for task in research)
            if ready:
                if session.in_transaction():
                    await session.commit()
                await critique(session, run_id)
            if session.in_transaction():
                await session.commit()
            opened = await repo.submit_for_approval(run_id)
            if opened is not None and auto_approve_enabled(dict(opened.configuration)):
                await repo.approve_run(run_id, "Evaluation harness auto-approved this run.")
            position = await _position(repo, run_id)
            # One gate visit per resume. A second visit is the worker's next tick.
            if position["phase"] == "gate":
                position = {**position, "phase": "done"}
            return position


async def synthesize_node(state: SchedulerState) -> dict[str, object]:
    run_id = uuid.UUID(state["run_id"])
    with span("node.synthesize", run_id=str(run_id)):
        maker = get_sessionmaker()
        async with maker() as session:
            await write_report(session, run_id)
            return await _position(ResearchRepository(session), run_id)


async def _position(repo: ResearchRepository, run_id: uuid.UUID) -> dict[str, object]:
    if repo.session.in_transaction():
        await repo.session.commit()
    run = await repo.get_run(run_id)
    tasks = await repo.list_tasks(run_id)
    completed = [task.id for task in tasks if task.status == "completed"]
    phase = _phase(run.status, tasks)
    return {"completed_ids": completed, "phase": phase}


def _phase(status: str, tasks: list) -> str:
    if status in {
        "PAUSED",
        "WAITING_PLAN_APPROVAL",
        "WAITING_APPROVAL",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
    }:
        return "done"
    if status == "SYNTHESIZING":
        return "synthesize"
    if status == "CREATED" or (status == "PLANNING" and not tasks):
        return "plan"
    # A plan that never reached RUNNING must not sit on the gate edge.
    # That edge routes to itself, so one leftover row pins the worker.
    if status != "RUNNING":
        return "done"
    research = [task for task in tasks if task.task_type == "research"]
    if any(task.status not in {"completed", "failed"} for task in research):
        return "research"
    return "gate"


def _run_configuration(run: object) -> dict[str, object]:
    configuration = dict(getattr(run, "configuration", {}) or {})
    llm_model = getattr(run, "llm_model", None)
    if isinstance(llm_model, str) and llm_model and "model" not in configuration:
        configuration["model"] = llm_model
    return configuration


async def _hold_if_requested(completed_ids: list[str]) -> None:
    path = os.environ.get("AXIOM_HOLD_FILE")
    if not path or "research-1" not in completed_ids or "research-2" in completed_ids:
        return
    while os.path.exists(path):
        await asyncio.sleep(0.05)
