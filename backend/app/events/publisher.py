"""Turn stored execution events into activity frames."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from app.persistence.models import ExecutionEvent

_ERROR = {"tool.failed", "run.failed"}
_WARNING = {"task.retry", "run.paused", "submit_for_approval", "submit_plan_for_approval"}
_SUCCESS = {"task.completed", "run.completed", "complete", "approve", "approve_plan"}


def severity(event: ExecutionEvent) -> str:
    blob = f"{event.event_type} {json.dumps(event.payload, default=str)}".lower()
    if event.event_type in _ERROR or "budget" in blob:
        return "error"
    if event.event_type in _WARNING:
        return "warning"
    if event.event_type in _SUCCESS:
        return "success"
    return "info"


def message(event: ExecutionEvent, task_label: str | None) -> str:
    label = task_label or "The task"
    kind = event.event_type
    if kind == "run.paused":
        return "The run was paused."
    if kind == "run.resumed":
        if event.payload.get("from") == "FAILED" or event.payload.get("resumed_from_failure"):
            return "Run resumed after failure."
        return "The run was resumed."
    if kind == "run.cancelled":
        return "The run was cancelled."
    if kind == "task.completed":
        return f"{label} finished."
    if kind == "tool.failed":
        if event.payload.get("policy_blocked"):
            return f"{label} hit a tool error (blocked by domain policy)."
        return f"{label} hit a tool error."
    if kind == "tool.completed":
        return f"{label} finished a tool call."
    if kind == "start_planning":
        return "Planning started."
    if kind == "accept_plan":
        return "The plan was accepted."
    if kind == "submit_plan_for_approval":
        return "Plan ready for approval."
    if kind == "approve_plan":
        return "Plan was approved."
    if kind == "replan":
        return "Re-planning was requested."
    if kind == "submit_for_approval":
        return "Waiting for approval."
    if kind == "approve":
        return "Synthesis was approved."
    if kind == "revise":
        return "Revision was requested."
    if kind in {"fail", "run.failed"}:
        return "The run failed."
    if kind == "complete":
        return "The run completed."
    if "budget" in json.dumps(event.payload, default=str).lower():
        return "The run hit its budget."
    return "The run recorded an update."


def activity(event: ExecutionEvent, task_label: str | None) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": str(event.sequence),
        "at": _iso(event.timestamp),
        "severity": severity(event),
        "message": message(event, task_label),
    }
    if event.task_id:
        payload["taskId"] = event.task_id
        if task_label:
            payload["taskLabel"] = task_label
    return payload


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
