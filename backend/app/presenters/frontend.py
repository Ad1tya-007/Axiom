"""Run and graph JSON. Preview and liveElapsedMs stay off the payload."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.domain.state_machine import frontend_status
from app.persistence.models import Approval, Evidence, ResearchRun, ResearchTask, Source

_LIVE = {"CREATED", "PLANNING", "RUNNING", "SYNTHESIZING", "WAITING_APPROVAL"}
_KIND = {"research": "research", "critic": "critic", "synthesis": "synthesis"}
_WORKER = {
    "researcher": "Researcher",
    "critic": "Evidence critic",
    "synthesizer": "Synthesizer",
}
_SUBTITLE = {
    "research": "Researcher",
    "critic": "Check support",
    "synthesis": "Final report",
}


def present_run(
    run: ResearchRun,
    *,
    source_count: int,
    demo_mode: bool,
    approval: dict[str, object] | None = None,
    retries: int = 0,
) -> dict[str, object]:
    labels = frontend_status(run.status)
    payload = {
        "id": str(run.id),
        "question": run.question,
        "status": labels.status,
        "sourceCount": source_count,
        "startedAt": _iso(run.started_at),
        "updatedAt": _iso(run.updated_at),
        "completedAt": _iso(run.completed_at),
        "durationMs": _duration_ms(run),
        "phase": run.current_phase or labels.phase,
        "errorSummary": run.error_summary,
        "config": run.configuration,
        "hasReport": run.final_report_id is not None,
        "demoMode": demo_mode,
        "backendStatus": run.status,
        "metrics": _metrics(run, demo_mode=demo_mode, retries=retries),
    }
    if approval is not None:
        payload["approval"] = approval
    return payload


def present_graph(
    run: ResearchRun,
    tasks: list[ResearchTask],
    sources: list[Source],
    evidence: list[Evidence],
) -> dict[str, object]:
    by_id = {task.id: task for task in tasks}
    depths = {task.id: _depth(task.id, by_id, {}) for task in tasks}
    columns: dict[int, list[str]] = {0: ["supervisor"]}
    for task in tasks:
        columns.setdefault(depths[task.id], []).append(task.id)
    positions = {
        node_id: {"x": column * 300, "y": row * 168}
        for column, node_ids in columns.items()
        for row, node_id in enumerate(node_ids)
    }
    sources_by_id = {source.id: source for source in sources}
    evidence_by_task: dict[str, list[Evidence]] = {}
    for item in evidence:
        evidence_by_task.setdefault(item.task_id, []).append(item)

    nodes = [_supervisor_node(run, tasks, positions["supervisor"])]
    nodes.extend(
        _task_node(task, positions[task.id], sources_by_id, evidence_by_task.get(task.id, []))
        for task in tasks
    )
    if run.status == "WAITING_APPROVAL":
        for node in nodes:
            if node["kind"] == "critic":
                node["state"] = "waiting_approval"
    states = {node["id"]: node["state"] for node in nodes}
    edges = _edges(tasks, states)
    return {"runId": str(run.id), "nodes": nodes, "edges": edges}


def _supervisor_node(
    run: ResearchRun, tasks: list[ResearchTask], position: dict[str, int]
) -> dict[str, object]:
    if run.status == "FAILED" and not tasks:
        state = "failed"
    elif tasks:
        state = "completed"
    elif run.status == "PLANNING":
        state = "running"
    else:
        state = "queued"
    output = {"taskIds": [task.id for task in tasks]} if tasks else None
    return {
        "id": "supervisor",
        "kind": "supervisor",
        "title": "Supervisor",
        "subtitle": "Plan & coordinate",
        "state": state,
        "worker": "Supervisor",
        "attempt": 1 if tasks else 0,
        "maxAttempts": 2,
        "durationMs": None,
        "summary": run.error_summary or "",
        "input": {"question": run.question, "config": run.configuration},
        "output": output,
        "sources": [],
        "position": position,
    }


def _task_node(
    task: ResearchTask,
    position: dict[str, int],
    sources_by_id: dict[uuid.UUID, Source],
    evidence: list[Evidence],
) -> dict[str, object]:
    linked: list[Source] = []
    seen: set[uuid.UUID] = set()
    for item in evidence:
        source = sources_by_id.get(item.source_id)
        if source is None or source.id in seen:
            continue
        seen.add(source.id)
        linked.append(source)
    node: dict[str, object] = {
        "id": task.id,
        "kind": _KIND.get(task.task_type, "research"),
        "title": task.title,
        "subtitle": _SUBTITLE.get(task.task_type, task.assigned_worker),
        "state": task.status,
        "worker": _WORKER.get(task.assigned_worker, task.assigned_worker),
        "attempt": task.attempt_count,
        "maxAttempts": task.max_attempts,
        "durationMs": _task_duration(task),
        "summary": _summary(task),
        "input": task.input_json or {"question": task.question},
        "output": task.output_json,
        "sources": [_source_json(source) for source in linked],
        "position": position,
    }
    number = _task_number(task.id)
    if number is not None:
        node["taskNumber"] = number
    if linked:
        node["sourceCount"] = len(linked)
    if task.error_json and "class" in task.error_json and "message" in task.error_json:
        node["error"] = {
            "class": task.error_json["class"],
            "message": task.error_json["message"],
        }
    return node


def _edges(tasks: list[ResearchTask], states: dict[str, object]) -> list[dict[str, str]]:
    raw: list[tuple[str, str]] = []
    for task in tasks:
        if task.task_type == "research" and not task.dependencies:
            raw.append(("supervisor", task.id))
        for dependency in task.dependencies:
            raw.append((dependency, task.id))
    edges = []
    for source, target in raw:
        edges.append(
            {
                "id": f"e-{source}-{target}",
                "source": source,
                "target": target,
                "tone": _tone(str(states.get(source)), str(states.get(target))),
            }
        )
    return edges


def _tone(source: str, target: str) -> str:
    if source == "failed":
        return "failed"
    if source == "completed" and target == "completed":
        return "done"
    if target in {"running", "retry"}:
        return "active"
    return "neutral"


def _depth(task_id: str, by_id: dict[str, ResearchTask], memo: dict[str, int]) -> int:
    if task_id in memo:
        return memo[task_id]
    task = by_id[task_id]
    if not task.dependencies:
        memo[task_id] = 0
    else:
        memo[task_id] = 1 + max(_depth(dep, by_id, memo) for dep in task.dependencies)
    return memo[task_id]


def _summary(task: ResearchTask) -> str:
    if isinstance(task.output_json, dict) and isinstance(task.output_json.get("summary"), str):
        return str(task.output_json["summary"])
    if task.error_json and isinstance(task.error_json.get("message"), str):
        return str(task.error_json["message"])
    return ""


def _task_number(task_id: str) -> int | None:
    prefix = "research-"
    if not task_id.startswith(prefix):
        return None
    suffix = task_id[len(prefix) :]
    if suffix.isdigit():
        return int(suffix)
    return None


def _task_duration(task: ResearchTask) -> int | None:
    if task.started_at is None or task.completed_at is None:
        return None
    return int((task.completed_at - task.started_at).total_seconds() * 1000)


def _duration_ms(run: ResearchRun) -> int | None:
    if run.status in _LIVE or run.started_at is None:
        return None
    end = run.completed_at or run.updated_at
    if end is None:
        return None
    return int((end - run.started_at).total_seconds() * 1000)


def _source_json(source: Source) -> dict[str, str]:
    return {
        "id": str(source.id),
        "title": source.title,
        "domain": source.domain,
        "url": source.url,
        "publisher": source.publisher,
        "retrievedAt": _iso(source.retrieved_at) or "",
        "excerpt": source.excerpt,
    }


_OUTLINE = [
    {"id": "summary", "label": "Executive summary"},
    {"id": "findings", "label": "Findings"},
    {"id": "evidence", "label": "Evidence"},
    {"id": "conflict", "label": "Disagreements and uncertainties"},
    {"id": "limits", "label": "Limitations"},
    {"id": "sources", "label": "Sources"},
]


def approval_payload(approval: Approval, unresolved: list[str]) -> dict[str, object]:
    """The proposal shown while a person decides. It is not a report."""

    return {
        "status": approval.status,
        "note": approval.reviewer_instruction,
        "unresolved": unresolved,
        "outline": _OUTLINE,
    }


def present_report(run: ResearchRun, report: object, sources: list[Source]) -> dict[str, object]:
    stored = report.structured_sections
    return {
        "runId": str(run.id),
        "title": stored["title"],
        "summary": stored["summary"],
        "generatedAt": _iso(report.created_at),
        "citationCoverage": stored["citationCoverage"],
        "outline": stored["outline"],
        "blocks": stored["blocks"],
        "sources": [_source_json(source) for source in sources],
        "limitations": stored["limitations"],
    }


def _metrics(run: ResearchRun, *, demo_mode: bool, retries: int) -> dict[str, object]:
    estimate = None if demo_mode or run.cost_estimate is None else str(run.cost_estimate)
    return {
        "toolCalls": run.tool_call_count,
        "iterations": run.iteration_count,
        "retries": retries,
        "promptTokens": None,
        "completionTokens": None,
        "costEstimate": estimate,
        "costLabel": "unavailable" if estimate is None else "token estimate",
    }


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
