"""Turn stored execution events into activity frames."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from app.core.logging import sanitize_error_message, sanitize_url, scrub_secrets
from app.persistence.models import ExecutionEvent

_ERROR = {"tool.failed", "run.failed", "run.guard_blocked"}
_WARNING = {
    "task.retry",
    "run.paused",
    "submit_for_approval",
    "submit_plan_for_approval",
    "content.injection_flagged",
}
_SUCCESS = {"task.completed", "run.completed", "complete", "approve", "approve_plan"}


def _short_target(tool_name: str, raw_target: object) -> str:
    if not isinstance(raw_target, str) or not raw_target.strip():
        return ""
    cleaned = sanitize_url(raw_target) if tool_name == "fetch_page" else scrub_secrets(raw_target)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) > 96:
        return cleaned[:93].rstrip() + "..."
    return cleaned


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
    payload = event.payload if isinstance(event.payload, dict) else {}
    if kind == "run.paused":
        return "The run was paused."
    if kind == "run.resumed":
        if payload.get("from") == "FAILED" or payload.get("resumed_from_failure"):
            return "Run resumed after failure."
        return "The run was resumed."
    if kind == "run.cancelled":
        return "The run was cancelled."
    if kind == "task.completed":
        return f"{label} finished."
    if kind == "tool.failed":
        tool_name = str(payload.get("tool_name") or "").strip()
        target = _short_target(tool_name, payload.get("target"))
        reason = (
            sanitize_error_message(str(payload.get("message") or ""), max_length=120)
            if payload.get("message")
            else ""
        )
        if payload.get("policy_blocked"):
            if tool_name and target:
                detail = f" ({reason})" if reason else ""
                return f"{label} hit a tool error: {tool_name} {target} blocked by policy{detail}."
            if tool_name:
                return f"{label} hit a tool error: {tool_name} blocked by policy."
            return f"{label} hit a tool error (blocked by domain policy)."
        if tool_name:
            target_part = f" ({target})" if target else ""
            reason_part = f": {reason}" if reason else ""
            return f"{label} hit a tool error on {tool_name}{target_part}{reason_part}."
        return f"{label} hit a tool error."
    if kind == "tool.completed":
        tool_name = str(payload.get("tool_name") or "").strip()
        if not tool_name:
            return f"{label} finished a tool call."
        target = _short_target(tool_name, payload.get("target"))
        latency_ms = payload.get("latency_ms")
        retry_count = payload.get("retry_count")
        target_part = f" ({target})" if target else ""
        meta_parts: list[str] = []
        if isinstance(latency_ms, int) and not isinstance(latency_ms, bool):
            meta_parts.append(f"{latency_ms}ms")
        if isinstance(retry_count, int) and not isinstance(retry_count, bool) and retry_count > 0:
            suffix = "retry" if retry_count == 1 else "retries"
            meta_parts.append(f"{retry_count} {suffix}")
        meta = f" in {', '.join(meta_parts)}" if meta_parts else ""
        return f"{label} ran {tool_name}{target_part}{meta}."
    if kind == "tool.replayed":
        tool_name = str(payload.get("tool_name") or "").strip()
        target = _short_target(tool_name, payload.get("target"))
        if tool_name and target:
            return f"{label} reused cached {tool_name} ({target})."
        if tool_name:
            return f"{label} reused cached {tool_name}."
        return f"{label} reused a cached tool result."
    if kind == "start_planning":
        return "Planning started."
    if kind == "accept_plan":
        return "The plan was accepted."
    if kind == "submit_plan_for_approval":
        return "Plan ready for approval."
    if kind == "approve_plan":
        diff = payload.get("diff")
        if isinstance(diff, dict):
            added = len(diff.get("added") or []) if isinstance(diff.get("added"), list) else 0
            removed = len(diff.get("removed") or []) if isinstance(diff.get("removed"), list) else 0
            modified = len(diff.get("modified") or []) if isinstance(diff.get("modified"), list) else 0
            parts = []
            if added:
                parts.append(f"+{added} added")
            if removed:
                parts.append(f"-{removed} removed")
            if modified:
                parts.append(f"{modified} edited")
            if parts:
                return f"Plan was approved with edits ({', '.join(parts)})."
        return "Plan was approved."
    if kind == "replan":
        return "Re-planning was requested."
    if kind == "submit_for_approval":
        return "Waiting for approval."
    if kind == "approve":
        excluded_sources = payload.get("excluded_source_ids")
        excluded_evidence = payload.get("excluded_evidence_ids")
        src_count = len(excluded_sources) if isinstance(excluded_sources, list) else 0
        ev_count = len(excluded_evidence) if isinstance(excluded_evidence, list) else 0
        if src_count or ev_count:
            parts = []
            if src_count:
                parts.append(f"{src_count} {'source' if src_count == 1 else 'sources'}")
            if ev_count and not src_count:
                parts.append(f"{ev_count} {'passage' if ev_count == 1 else 'passages'}")
            return f"Synthesis was approved (excluded {', '.join(parts)})."
        return "Synthesis was approved."
    if kind == "revise":
        targets = payload.get("target_task_ids")
        if isinstance(targets, list) and targets:
            rendered = ", ".join(str(item) for item in targets)
            return f"Revision was requested for {rendered}."
        return "Revision was requested."
    if kind == "content.injection_flagged":
        domain = str(payload.get("domain") or "").strip()
        severity_label = str(payload.get("severity") or "medium").strip()
        target = f" from {domain}" if domain else ""
        if severity_label == "high":
            return f"{label} flagged and redacted severe prompt-injection text{target}; review evidence carefully."
        return f"{label} redacted suspected prompt-injection text{target}."
    if kind == "run.guard_blocked":
        return "The run was stopped by prompt safety guardrails."
    if kind in {"fail", "run.failed"}:
        return "The run failed."
    if kind == "complete":
        return "The run completed."
    if "budget" in json.dumps(payload, default=str).lower():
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
