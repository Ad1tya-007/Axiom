"""Run and graph JSON. Preview and liveElapsedMs stay off the payload."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone

from app.core.logging import (
    sanitize_error_message,
    sanitize_mapping,
    sanitize_url,
    scrub_secrets,
)
from app.domain.budgets import ITERATION_CAP, REPLAN_CAP, TOOL_CALL_CAPS
from app.domain.follow_up import extract_follow_up_context
from app.domain.schemas import (
    domain_policy_from_config,
    parse_run_config,
    public_run_configuration,
    seed_sources_from_config,
)
from app.domain.state_machine import frontend_status
from app.persistence.models import (
    Approval,
    Evidence,
    Report,
    ReportShareLink,
    ResearchRun,
    ResearchTask,
    Source,
    ToolCall,
)

_CITE_TOKEN = re.compile(r"\{\{([^{}]+)\}\}")
_UNTRUSTED_WRAP = re.compile(
    r"<untrusted_[a-z0-9_]+ nonce=\"[^\"]+\">\s*(.*?)\s*</untrusted_[a-z0-9_]+>",
    re.IGNORECASE | re.DOTALL,
)

_LIVE = {
    "CREATED",
    "PLANNING",
    "WAITING_PLAN_APPROVAL",
    "RUNNING",
    "SYNTHESIZING",
    "WAITING_APPROVAL",
}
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


def _lineage_ref(run: ResearchRun) -> dict[str, object]:
    labels = frontend_status(run.status)
    return {
        "id": str(run.id),
        "question": scrub_secrets(run.question),
        "status": labels.status,
        "backendStatus": run.status,
        "hasReport": run.final_report_id is not None,
        "createdAt": _iso(run.created_at),
        "completedAt": _iso(run.completed_at),
        "config": _safe_run_config(run),
    }


def present_run(
    run: ResearchRun,
    *,
    source_count: int,
    demo_mode: bool,
    approval: dict[str, object] | None = None,
    collected: dict[str, object] | None = None,
    retries: int = 0,
    parent_run: ResearchRun | None = None,
    follow_ups: Sequence[ResearchRun] | None = None,
    follow_up_count: int | None = None,
) -> dict[str, object]:
    labels = frontend_status(run.status)
    config = public_run_configuration(run.configuration)
    config.pop("followUpContext", None)
    if run.llm_model and "model" not in config:
        config["model"] = run.llm_model
    parent_run_id = getattr(run, "parent_run_id", None)
    payload: dict[str, object] = {
        "id": str(run.id),
        "parentRunId": str(parent_run_id) if parent_run_id is not None else None,
        "question": run.question,
        "status": labels.status,
        "sourceCount": source_count,
        "startedAt": _iso(run.started_at),
        "updatedAt": _iso(run.updated_at),
        "completedAt": _iso(run.completed_at),
        "durationMs": _duration_ms(run),
        "phase": run.current_phase or labels.phase,
        "errorSummary": run.error_summary,
        "config": config,
        "hasReport": run.final_report_id is not None,
        "demoMode": demo_mode,
        "backendStatus": run.status,
        "metrics": _metrics(run, demo_mode=demo_mode, retries=retries),
    }
    if follow_up_count is not None:
        payload["followUpCount"] = follow_up_count
    elif follow_ups is not None:
        payload["followUpCount"] = len(follow_ups)
    if parent_run is not None:
        payload["parentRun"] = _lineage_ref(parent_run)
    if follow_ups is not None:
        payload["followUps"] = [_lineage_ref(child) for child in follow_ups]
    follow_up_context = extract_follow_up_context(run.configuration)
    if follow_up_context is not None:
        payload["followUpContext"] = follow_up_context
    if approval is not None:
        payload["approval"] = approval
    if collected is not None:
        payload["collected"] = collected
    return payload


def present_graph(
    run: ResearchRun,
    tasks: list[ResearchTask],
    sources: list[Source],
    evidence: list[Evidence],
    tool_calls: list[ToolCall] | None = None,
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
    for item in _ordered_evidence(evidence):
        evidence_by_task.setdefault(item.task_id, []).append(item)
    tool_calls_by_task: dict[str, list[ToolCall]] = {}
    for call in _ordered_tool_calls(tool_calls or []):
        tool_calls_by_task.setdefault(call.task_id, []).append(call)

    nodes = [_supervisor_node(run, tasks, positions["supervisor"])]
    nodes.extend(
        _task_node(
            task,
            positions[task.id],
            sources_by_id,
            evidence_by_task.get(task.id, []),
            tool_calls_by_task.get(task.id, []),
        )
        for task in tasks
    )
    if run.status == "WAITING_PLAN_APPROVAL":
        for node in nodes:
            if node["kind"] == "supervisor":
                node["state"] = "waiting_approval"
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
        "input": {"question": run.question, "config": public_run_configuration(run.configuration)},
        "output": output,
        "sources": [],
        "toolCalls": [],
        "position": position,
    }


def _task_node(
    task: ResearchTask,
    position: dict[str, int],
    sources_by_id: dict[uuid.UUID, Source],
    evidence: list[Evidence],
    tool_calls: list[ToolCall] | None = None,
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
        "toolCalls": [present_tool_call(call) for call in (tool_calls or [])],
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


def _source_json(source: Source) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": str(source.id),
        "title": source.title,
        "domain": source.domain,
        "url": source.url,
        "publisher": source.publisher,
        "retrievedAt": _iso(source.retrieved_at) or "",
        "excerpt": source.excerpt,
    }
    raw_metadata = getattr(source, "metadata_json", None)
    metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
    if metadata.get("seed_source") is True:
        payload["origin"] = "seed"
        if metadata.get("seed_kind"):
            payload["seedKind"] = metadata.get("seed_kind")
        if metadata.get("filename"):
            payload["filename"] = metadata.get("filename")
    return payload


_OUTLINE = [
    {"id": "summary", "label": "Executive summary"},
    {"id": "findings", "label": "Findings"},
    {"id": "evidence", "label": "Evidence"},
    {"id": "conflict", "label": "Disagreements and uncertainties"},
    {"id": "limits", "label": "Limitations"},
    {"id": "sources", "label": "Sources"},
]


def approval_payload(
    approval: Approval,
    unresolved: list[str],
    *,
    collected: dict[str, object] | None = None,
) -> dict[str, object]:
    """The proposal shown while a person decides. It is not a report."""

    payload: dict[str, object] = {
        "gate": "evidence",
        "status": approval.status,
        "note": approval.reviewer_instruction,
        "unresolved": unresolved,
        "outline": _OUTLINE,
    }
    snapshot_hash = getattr(approval, "evidence_snapshot_hash", None)
    if snapshot_hash:
        payload["snapshotHash"] = snapshot_hash
    decision = getattr(approval, "decision_payload_json", None)
    if isinstance(decision, dict):
        if isinstance(decision.get("excludedSourceIds"), list):
            payload["excludedSourceIds"] = [
                str(item) for item in decision["excludedSourceIds"]
            ]
        if isinstance(decision.get("excludedEvidenceIds"), list):
            payload["excludedEvidenceIds"] = [
                str(item) for item in decision["excludedEvidenceIds"]
            ]
        if isinstance(decision.get("targetTaskIds"), list):
            payload["targetTaskIds"] = [
                str(item) for item in decision["targetTaskIds"]
            ]
    if collected is not None:
        payload["collected"] = collected
    return payload


def plan_approval_payload(
    approval: Approval,
    tasks: list[ResearchTask],
    *,
    run: ResearchRun,
    replan_count: int = 0,
) -> dict[str, object]:
    """The pre-execution plan proposal shown before researchers invoke any tools."""

    allowed_domains, blocked_domains = domain_policy_from_config(dict(run.configuration))
    seed_urls, seed_documents = seed_sources_from_config(dict(run.configuration))
    payload: dict[str, object] = {
        "gate": "plan",
        "status": approval.status,
        "note": approval.reviewer_instruction,
        "unresolved": [],
        "outline": _OUTLINE,
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "question": task.question,
                "taskType": task.task_type,
                "dependencies": list(task.dependencies),
            }
            for task in tasks
        ],
        "allowedDomains": allowed_domains,
        "blockedDomains": blocked_domains,
        "seedUrls": seed_urls,
        "seedDocuments": [
            {
                key: item[key]
                for key in ("id", "filename", "mediaType", "charCount", "pageCount", "title")
                if key in item and item[key] is not None
            }
            for item in seed_documents
        ],
        "replanCount": replan_count,
        "maxReplans": REPLAN_CAP,
    }
    plan_snapshot_hash = getattr(approval, "plan_snapshot_hash", None)
    if plan_snapshot_hash:
        payload["planSnapshotHash"] = plan_snapshot_hash
    decision = getattr(approval, "decision_payload_json", None)
    if isinstance(decision, dict) and isinstance(decision.get("diff"), dict):
        payload["planDiff"] = decision["diff"]
    return payload


def collected_evidence(
    tasks: list[ResearchTask],
    sources: list[Source],
    evidence: list[Evidence],
    *,
    unresolved: list[str],
) -> dict[str, object]:
    """Persisted research, sources, passages, and critic notes. No prompts or tool dumps."""

    by_source = {source.id: source for source in sources}
    critic_task = _critic_task(tasks)
    judgments = _judgments(critic_task)
    by_judgment = {str(item["evidenceId"]): item for item in judgments}
    return {
        "findings": [_finding(task) for task in tasks if task.task_type == "research"],
        "sources": [_collected_source(source) for source in _ordered_sources(sources)],
        "evidence": [
            _collected_passage(item, by_source.get(item.source_id), by_judgment.get(str(item.id)))
            for item in _ordered_evidence(evidence)
        ],
        "critic": _critic_collected(critic_task, unresolved, judgments),
    }


def _critic_task(tasks: list[ResearchTask]) -> ResearchTask | None:
    named = next((task for task in tasks if task.id == "critic"), None)
    if named is not None:
        return named
    return next((task for task in tasks if task.task_type == "critic"), None)


def _finding(task: ResearchTask) -> dict[str, str]:
    return {
        "taskId": task.id,
        "title": task.title,
        "question": task.question,
        "status": task.status,
        "summary": _summary(task),
    }


def _ordered_sources(sources: list[Source]) -> list[Source]:
    return sorted(sources, key=lambda source: (source.retrieved_at, str(source.id)))


def _ordered_evidence(evidence: list[Evidence]) -> list[Evidence]:
    return sorted(evidence, key=lambda item: (item.created_at, str(item.id)))


def _source_injection_info(source: Source | None) -> tuple[bool, str | None]:
    if source is None:
        return False, None
    meta = getattr(source, "metadata_json", None)
    if not isinstance(meta, dict) or not meta.get("injection_flagged"):
        return False, None
    severity = meta.get("injection_severity")
    return True, str(severity) if isinstance(severity, str) and severity else None


def _collected_source(source: Source) -> dict[str, object]:
    payload: dict[str, object] = _source_json(source)
    payload["fetchStatus"] = source.fetch_status
    flagged, severity = _source_injection_info(source)
    if flagged:
        payload["injectionFlagged"] = True
        if severity is not None:
            payload["injectionSeverity"] = severity
    return payload


def _collected_passage(
    item: Evidence,
    source: Source | None,
    judgment: dict[str, str] | None,
) -> dict[str, object]:
    row: dict[str, object] = {
        "id": str(item.id),
        "taskId": item.task_id,
        "sourceId": str(item.source_id),
        "claim": item.claim,
        "passage": item.passage,
        "evidenceType": item.evidence_type,
        "supportStatus": item.support_status,
        "title": source.title if source is not None else "",
        "url": source.url if source is not None else "",
        "domain": source.domain if source is not None else "",
        "publisher": source.publisher if source is not None else "",
        "excerpt": source.excerpt if source is not None else "",
    }
    if judgment is not None and "semanticSupport" in judgment:
        row["semanticSupport"] = judgment["semanticSupport"]
    flagged, severity = _source_injection_info(source)
    if flagged:
        row["injectionFlagged"] = True
        if severity is not None:
            row["injectionSeverity"] = severity
    return row


def _judgments(task: ResearchTask | None) -> list[dict[str, str]]:
    output = task.output_json if task is not None and isinstance(task.output_json, dict) else None
    raw = output.get("judgments") if isinstance(output, dict) else None
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("evidence_id"), str):
            continue
        row = {"evidenceId": str(item["evidence_id"])}
        if isinstance(item.get("support_status"), str):
            row["supportStatus"] = str(item["support_status"])
        if isinstance(item.get("semantic_support"), str):
            row["semanticSupport"] = str(item["semantic_support"])
        rows.append(row)
    return rows


def _critic_collected(
    task: ResearchTask | None,
    unresolved: list[str],
    judgments: list[dict[str, str]],
) -> dict[str, object] | None:
    if task is None or not isinstance(task.output_json, dict):
        return None
    output = task.output_json
    summary = output.get("summary")
    gaps = [
        {"evidenceId": item["evidenceId"], "semanticSupport": item["semanticSupport"]}
        for item in judgments
        if item.get("semanticSupport") in {"contradicts", "unclear"}
    ]
    return {
        "summary": summary if isinstance(summary, str) else _summary(task),
        "issues": list(unresolved),
        "failedTasks": _string_list(output.get("failed_tasks")),
        "revisionsIgnored": _string_list(output.get("revisions_ignored")),
        "judgments": judgments,
        "gaps": gaps,
    }


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def has_collected_data(collected: dict[str, object]) -> bool:
    findings = collected.get("findings")
    sources = collected.get("sources")
    evidence = collected.get("evidence")
    critic = collected.get("critic")
    return bool(findings or sources or evidence or critic is not None)


def _safe_run_config(run: ResearchRun) -> dict[str, object]:
    raw = public_run_configuration(run.configuration)
    config = {
        key: raw[key]
        for key in (
            "depth",
            "sources",
            "budget",
            "model",
            "requirePlanApproval",
            "allowedDomains",
            "blockedDomains",
            "seedUrls",
            "seedDocuments",
            "synthesisGuidance",
        )
        if key in raw and raw[key] is not None
    }
    if isinstance(config.get("synthesisGuidance"), str):
        config["synthesisGuidance"] = scrub_secrets(str(config["synthesisGuidance"]))
    if run.llm_model and "model" not in config:
        config["model"] = run.llm_model
    return config


def collected_export_payload(
    run: ResearchRun, collected: dict[str, object]
) -> dict[str, object]:
    """Serializable export of run metadata and collected dossier with no secrets."""

    labels = frontend_status(run.status)
    return {
        "run": {
            "id": str(run.id),
            "question": run.question,
            "status": labels.status,
            "backendStatus": run.status,
            "phase": run.current_phase or labels.phase,
            "errorSummary": run.error_summary,
            "config": _safe_run_config(run),
            "startedAt": _iso(run.started_at),
            "updatedAt": _iso(run.updated_at),
            "completedAt": _iso(run.completed_at),
        },
        "collected": collected,
    }


def collected_markdown(run: ResearchRun, collected: dict[str, object]) -> str:
    """Format the persisted collected dossier as a clean Markdown document."""

    labels = frontend_status(run.status)
    config = _safe_run_config(run)
    findings = collected.get("findings") if isinstance(collected.get("findings"), list) else []
    sources = collected.get("sources") if isinstance(collected.get("sources"), list) else []
    evidence = collected.get("evidence") if isinstance(collected.get("evidence"), list) else []
    critic = collected.get("critic") if isinstance(collected.get("critic"), dict) else None

    lines: list[str] = [
        f"# Collected Research Data: {run.question}",
        "",
        "## Run Metadata",
        "",
        f"- **Run ID:** `{run.id}`",
        f"- **Status:** {labels.phase} (`{run.status}`)",
        f"- **Phase:** {run.current_phase or labels.phase}",
    ]
    if config:
        parts = [f"{key}={value}" for key, value in config.items()]
        lines.append(f"- **Configuration:** {', '.join(parts)}")
    if run.started_at is not None:
        lines.append(f"- **Started:** {_iso(run.started_at)}")
    if run.updated_at is not None:
        lines.append(f"- **Updated:** {_iso(run.updated_at)}")
    if run.completed_at is not None:
        lines.append(f"- **Stopped / Completed:** {_iso(run.completed_at)}")
    if run.error_summary:
        lines.append(f"- **Failure Reason:** {run.error_summary}")

    accepted = sum(1 for item in evidence if isinstance(item, dict) and item.get("supportStatus") == "supported")
    snippet_only = sum(
        1 for item in evidence if isinstance(item, dict) and item.get("supportStatus") == "snippet_only"
    )
    rejected = sum(1 for item in evidence if isinstance(item, dict) and item.get("supportStatus") == "unsupported")
    lines.extend(
        [
            f"- **Collected Totals:** {len(findings)} research tasks · {len(sources)} sources · "
            f"{len(evidence)} evidence passages "
            f"({accepted} accepted, {snippet_only} snippet-only, {rejected} rejected)",
            "",
            "## Research Findings",
            "",
        ]
    )

    if not findings:
        lines.extend(["No research findings were stored for this run.", ""])
    else:
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            title = str(finding.get("title") or finding.get("taskId") or "Research task")
            task_id = str(finding.get("taskId") or "")
            status = str(finding.get("status") or "")
            question = str(finding.get("question") or "")
            summary = str(finding.get("summary") or "")
            heading = f"### {title} (`{task_id}`)" if task_id else f"### {title}"
            lines.extend([heading, ""])
            if status:
                lines.append(f"- **Status:** `{status}`")
            if question:
                lines.append(f"- **Question:** {question}")
            lines.append(f"- **Summary:** {summary or 'No summary was stored.'}")
            lines.append("")

    lines.extend(["## Collected Sources", ""])
    if not sources:
        lines.extend(["No sources were stored for this run.", ""])
    else:
        for index, source in enumerate(sources, start=1):
            if not isinstance(source, dict):
                continue
            title = str(source.get("title") or source.get("url") or f"Source {index}")
            url = str(source.get("url") or "")
            publisher = str(source.get("publisher") or "")
            domain = str(source.get("domain") or "")
            retrieved = str(source.get("retrievedAt") or "")
            fetch_status = str(source.get("fetchStatus") or "")
            excerpt = str(source.get("excerpt") or "")
            lines.extend([f"### {index}. {title}", ""])
            if url:
                lines.append(f"- **URL:** {url}")
            attribution = publisher if publisher == domain else " · ".join(p for p in (publisher, domain) if p)
            if attribution:
                lines.append(f"- **Publisher / Domain:** {attribution}")
            if retrieved:
                lines.append(f"- **Retrieved:** {retrieved}")
            if fetch_status:
                lines.append(f"- **Fetch Status:** `{fetch_status}`")
            if excerpt:
                lines.extend(["", "> " + excerpt.replace("\n", "\n> ")])
            lines.append("")

    lines.extend(["## Evidence Passages", ""])
    if not evidence:
        lines.extend(["No evidence passages were stored for this run.", ""])
    else:
        for index, item in enumerate(evidence, start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "Untitled source")
            task_id = str(item.get("taskId") or "")
            support = str(item.get("supportStatus") or "")
            semantic = str(item.get("semanticSupport") or "")
            url = str(item.get("url") or "")
            publisher = str(item.get("publisher") or "")
            domain = str(item.get("domain") or "")
            claim = str(item.get("claim") or "")
            passage = str(item.get("passage") or "")
            excerpt = str(item.get("excerpt") or "")
            lines.extend([f"### {index}. {title}", ""])
            meta_parts = []
            if task_id:
                meta_parts.append(f"Task: `{task_id}`")
            if support:
                meta_parts.append(f"Support: `{support}`")
            if semantic:
                meta_parts.append(f"Semantic: `{semantic}`")
            if meta_parts:
                lines.append("- " + " · ".join(meta_parts))
            if url:
                lines.append(f"- **Source URL:** {url}")
            attribution = publisher if publisher == domain else " · ".join(p for p in (publisher, domain) if p)
            if attribution:
                lines.append(f"- **Publisher / Domain:** {attribution}")
            if claim:
                lines.append(f"- **Claim:** {claim}")
            if passage:
                lines.extend(["", "**Passage:**", "", passage])
            if excerpt and excerpt != passage:
                lines.extend(["", "**Source Excerpt:**", "", excerpt])
            lines.append("")

    lines.extend(["## Critic Review", ""])
    if critic is None:
        lines.extend(["The critic has not stored a review for this run.", ""])
    else:
        summary = str(critic.get("summary") or "The critic stored no summary.")
        lines.extend([summary, ""])
        issues = _string_list(critic.get("issues"))
        failed_tasks = _string_list(critic.get("failedTasks"))
        ignored = _string_list(critic.get("revisionsIgnored"))
        gaps = critic.get("gaps") if isinstance(critic.get("gaps"), list) else []

        lines.append("### Unresolved Issues")
        lines.append("")
        if issues:
            lines.extend(f"- {issue}" for issue in issues)
        else:
            lines.append("No unresolved issues were stored.")
        lines.append("")

        if failed_tasks:
            lines.append("### Failed Tasks")
            lines.append("")
            lines.extend(f"- `{task_id}`" for task_id in failed_tasks)
            lines.append("")

        if ignored:
            lines.append("### Ignored Revisions")
            lines.append("")
            lines.extend(f"- {item}" for item in ignored)
            lines.append("")

        lines.append("### Critic Gaps")
        lines.append("")
        if gaps:
            by_id = {
                str(item.get("id")): item
                for item in evidence
                if isinstance(item, dict) and item.get("id")
            }
            for gap in gaps:
                if not isinstance(gap, dict):
                    continue
                ev_id = str(gap.get("evidenceId") or "")
                semantic = str(gap.get("semanticSupport") or "")
                passage_row = by_id.get(ev_id)
                label = (
                    str(passage_row.get("title") or passage_row.get("claim") or ev_id)
                    if isinstance(passage_row, dict)
                    else ev_id
                )
                lines.append(f"- `{semantic}`: {label}")
        else:
            lines.append("No critic gaps were stored.")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _ordered_tool_calls(tool_calls: list[ToolCall]) -> list[ToolCall]:
    return sorted(tool_calls, key=lambda call: (call.created_at, str(call.id)))


def _ordered_approvals(approvals: list[Approval]) -> list[Approval]:
    return sorted(approvals, key=lambda item: (item.created_at, str(item.id)))


def _ordered_tasks(tasks: list[ResearchTask]) -> list[ResearchTask]:
    return sorted(tasks, key=lambda item: (item.created_at, str(item.id)))


def _parse_tool_request(tool_name: str, request_json: object) -> tuple[str | None, str | None, str | None, str]:
    raw: object = request_json
    if isinstance(raw, dict) and set(raw) == {"payload"} and isinstance(raw.get("payload"), str):
        try:
            raw = json.loads(raw["payload"])
        except json.JSONDecodeError:
            raw = raw["payload"]

    query: str | None = None
    url: str | None = None
    expression: str | None = None

    if isinstance(raw, dict):
        if isinstance(raw.get("query"), str) and raw["query"].strip():
            query = scrub_secrets(raw["query"]).strip()
        if isinstance(raw.get("url"), str) and raw["url"].strip():
            url = sanitize_url(raw["url"])
        if isinstance(raw.get("expression"), str) and raw["expression"].strip():
            expression = scrub_secrets(raw["expression"]).strip()
    elif isinstance(raw, str) and raw.strip():
        if tool_name == "fetch_page":
            url = sanitize_url(raw)
        elif tool_name == "web_search":
            query = scrub_secrets(raw).strip()
        else:
            expression = scrub_secrets(raw).strip()

    target = ""
    if tool_name == "web_search":
        target = query or ""
    elif tool_name == "fetch_page":
        target = url or ""
    elif tool_name == "calculate":
        target = expression or ""
    else:
        target = query or url or expression or ""
        if not target and isinstance(raw, dict):
            safe = sanitize_mapping(raw)
            for value in safe.values():
                if isinstance(value, str) and value.strip():
                    target = value.strip()
                    break
    return query, url, expression, target


def present_tool_call(call: ToolCall) -> dict[str, object]:
    """Secret-free, normalized telemetry for a persisted ToolCall (never raw HTML)."""

    policy_blocked = bool(getattr(call, "policy_blocked", False))
    error_class = getattr(call, "error_class", None)
    raw_error = getattr(call, "error_message", None)
    error_message = (
        sanitize_error_message(str(raw_error)) if isinstance(raw_error, str) and raw_error.strip() else None
    )
    if policy_blocked:
        status = "blocked"
    elif call.status == "committed" and error_class is None:
        status = "ok"
    elif error_class is not None:
        status = "failed"
    else:
        status = "started"
    query, url, expression, target = _parse_tool_request(call.tool_name, call.request_json)
    return {
        "id": str(call.id),
        "taskId": call.task_id,
        "attempt": int(call.attempt),
        "toolName": call.tool_name,
        "status": status,
        "rawStatus": call.status,
        "query": query,
        "url": url,
        "expression": expression,
        "target": target,
        "latencyMs": getattr(call, "latency_ms", None),
        "retryCount": int(getattr(call, "retry_count", 0) or 0),
        "cacheHits": int(getattr(call, "cache_hits", 0) or 0),
        "policyBlocked": policy_blocked,
        "errorClass": error_class,
        "errorMessage": error_message,
        "createdAt": _iso(call.created_at) or "",
        "committedAt": _iso(call.committed_at),
    }


def _matching_source_tool_calls(
    source: Source,
    task_ids: list[str],
    presented_by_task: dict[str, list[dict[str, object]]],
) -> tuple[str | None, list[dict[str, object]]]:
    urls = {sanitize_url(source.url)}
    if getattr(source, "canonical_url", None):
        urls.add(sanitize_url(str(source.canonical_url)))
    urls.discard("")
    matched: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    search_query: str | None = None
    for tid in task_ids:
        for tc in presented_by_task.get(tid, []):
            tc_id = str(tc["id"])
            if tc_id in seen_ids:
                continue
            tool_name = str(tc["toolName"])
            if tool_name == "web_search":
                if search_query is None and isinstance(tc.get("query"), str) and tc["query"]:
                    search_query = str(tc["query"])
                seen_ids.add(tc_id)
                matched.append(tc)
            elif tool_name == "fetch_page":
                tc_url = str(tc.get("url") or "")
                if not urls or tc_url in urls:
                    seen_ids.add(tc_id)
                    matched.append(tc)
    return search_query, matched


def _source_provenance(
    source: Source,
    linked_evidence: list[Evidence],
    tasks_by_id: dict[str, ResearchTask],
    judgments_by_id: dict[str, dict[str, str]],
    presented_by_task: dict[str, list[dict[str, object]]],
) -> dict[str, object]:
    task_ids: list[str] = []
    for item in linked_evidence:
        if item.task_id not in task_ids:
            task_ids.append(item.task_id)
    primary_task_id = task_ids[0] if task_ids else None
    primary_task = tasks_by_id.get(primary_task_id) if primary_task_id else None
    search_query, matched_calls = _matching_source_tool_calls(
        source, task_ids, presented_by_task
    )
    evidence_rows: list[dict[str, object]] = []
    for item in linked_evidence:
        judgment = judgments_by_id.get(str(item.id))
        row: dict[str, object] = {
            "id": str(item.id),
            "taskId": item.task_id,
            "claim": scrub_secrets(item.claim),
            "passage": scrub_secrets(item.passage),
            "evidenceType": item.evidence_type,
            "supportStatus": item.support_status,
        }
        if judgment is not None and "semanticSupport" in judgment:
            row["semanticSupport"] = judgment["semanticSupport"]
        evidence_rows.append(row)
    return {
        "taskId": primary_task_id,
        "taskTitle": scrub_secrets(primary_task.title) if primary_task is not None else None,
        "fetchStatus": getattr(source, "fetch_status", "ok"),
        "searchQuery": search_query,
        "evidence": evidence_rows,
        "toolCalls": matched_calls,
    }


def _approval_audit_entry(item: Approval) -> dict[str, object]:
    gate = str(getattr(item, "gate_type", "evidence") or "evidence")
    decision = getattr(item, "decision_payload_json", None)
    decision_dict = sanitize_mapping(decision) if isinstance(decision, dict) else {}
    if gate == "plan":
        snapshot_hash = getattr(item, "plan_snapshot_hash", None)
        pre_hash = decision_dict.get("preDecisionPlanHash")
        effective_hash = decision_dict.get("effectivePlanHash") or snapshot_hash
    else:
        snapshot_hash = getattr(item, "evidence_snapshot_hash", None)
        pre_hash = decision_dict.get("preDecisionSnapshotHash")
        effective_hash = decision_dict.get("effectiveSnapshotHash") or snapshot_hash

    plan_diff = decision_dict.get("diff") if isinstance(decision_dict.get("diff"), dict) else None
    allowed_domains = (
        [str(d) for d in decision_dict["allowedDomains"]]
        if isinstance(decision_dict.get("allowedDomains"), list)
        else None
    )
    blocked_domains = (
        [str(d) for d in decision_dict["blockedDomains"]]
        if isinstance(decision_dict.get("blockedDomains"), list)
        else None
    )
    excluded_source_ids = (
        [str(v) for v in decision_dict["excludedSourceIds"]]
        if isinstance(decision_dict.get("excludedSourceIds"), list)
        else []
    )
    excluded_evidence_ids = (
        [str(v) for v in decision_dict["excludedEvidenceIds"]]
        if isinstance(decision_dict.get("excludedEvidenceIds"), list)
        else []
    )
    target_task_ids = (
        [str(v) for v in decision_dict["targetTaskIds"]]
        if isinstance(decision_dict.get("targetTaskIds"), list)
        else []
    )
    created_task_ids = (
        [str(v) for v in decision_dict["createdTaskIds"]]
        if isinstance(decision_dict.get("createdTaskIds"), list)
        else []
    )
    return {
        "id": str(item.id),
        "gate": gate,
        "status": item.status,
        "note": scrub_secrets(str(item.reviewer_instruction or "")),
        "createdAt": _iso(item.created_at) or "",
        "resolvedAt": _iso(item.resolved_at),
        "snapshotHash": str(snapshot_hash) if snapshot_hash else None,
        "preDecisionSnapshotHash": str(pre_hash) if isinstance(pre_hash, str) and pre_hash else None,
        "effectiveSnapshotHash": (
            str(effective_hash) if isinstance(effective_hash, str) and effective_hash else None
        ),
        "planDiff": plan_diff,
        "allowedDomains": allowed_domains,
        "blockedDomains": blocked_domains,
        "excludedSourceIds": excluded_source_ids,
        "excludedEvidenceIds": excluded_evidence_ids,
        "targetTaskIds": target_task_ids,
        "createdTaskIds": created_task_ids,
    }


def _report_citation_counts(report: object) -> dict[str, int]:
    stored = getattr(report, "structured_sections", None)
    counts: dict[str, int] = {}
    texts: list[str] = []
    if isinstance(stored, dict):
        if isinstance(stored.get("summary"), str):
            texts.append(stored["summary"])
        blocks = stored.get("blocks")
        if isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                for key in ("text", "title", "body", "caption"):
                    value = block.get(key)
                    if isinstance(value, str):
                        texts.append(value)
                for key in ("items", "columns"):
                    values = block.get(key)
                    if isinstance(values, list):
                        texts.extend(str(entry) for entry in values)
                rows = block.get("rows")
                if isinstance(rows, list):
                    for row in rows:
                        if isinstance(row, list):
                            texts.extend(str(cell) for cell in row)
    for text in texts:
        for token in _CITE_TOKEN.findall(text):
            counts[token] = counts.get(token, 0) + 1
    return counts


def _report_approval_audit(approval: Approval) -> dict[str, object]:
    decision = getattr(approval, "decision_payload_json", None)
    decision_dict = sanitize_mapping(decision) if isinstance(decision, dict) else {}
    excluded_sources = (
        decision_dict.get("excludedSourceIds")
        if isinstance(decision_dict.get("excludedSourceIds"), list)
        else []
    )
    excluded_evidence = (
        decision_dict.get("excludedEvidenceIds")
        if isinstance(decision_dict.get("excludedEvidenceIds"), list)
        else []
    )
    pre_hash = decision_dict.get("preDecisionSnapshotHash")
    return {
        "snapshotHash": getattr(approval, "evidence_snapshot_hash", None),
        "preDecisionSnapshotHash": str(pre_hash) if isinstance(pre_hash, str) and pre_hash else None,
        "resolvedAt": _iso(getattr(approval, "resolved_at", None)),
        "excludedSourceCount": len(excluded_sources),
        "excludedEvidenceCount": len(excluded_evidence),
        "note": scrub_secrets(str(getattr(approval, "reviewer_instruction", "") or "")),
    }


def _unwrap_untrusted(value: str) -> str:
    cleaned = value
    while True:
        next_cleaned = _UNTRUSTED_WRAP.sub(r"\1", cleaned)
        if next_cleaned == cleaned:
            return cleaned.strip()
        cleaned = next_cleaned


def _public_text(value: str) -> str:
    return scrub_secrets(_unwrap_untrusted(value))


def _escape_md_label(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("\n", " ")
        .strip()
    )


def _escape_md_url(value: str) -> str:
    cleaned = sanitize_url(value).strip()
    if not cleaned:
        return ""
    return (
        cleaned.replace(" ", "%20")
        .replace("(", "%28")
        .replace(")", "%29")
    )


def export_report_filename(title: str, *, fallback: str = "axiom-shared-report") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:64]
    return f"axiom-{slug}.md" if slug else f"{fallback}.md"


def render_export_markdown(report: object, sources: list[Source]) -> str:
    """Resolve internal {{source-uuid}} tokens into numbered Markdown links + References footer."""

    raw_markdown = str(getattr(report, "markdown", "") or "")
    ordered_sources = _ordered_sources(sources)
    by_id: dict[str, tuple[int, str]] = {}
    references: list[dict[str, str]] = []

    for index, source in enumerate(ordered_sources, start=1):
        sid = str(source.id)
        md_url = _escape_md_url(source.url)
        by_id[sid] = (index, md_url)
        references.append(
            {
                "index": str(index),
                "title": scrub_secrets(source.title or source.url or f"Source {index}"),
                "url": md_url,
                "publisher": scrub_secrets(source.publisher or ""),
                "domain": source.domain or "",
            }
        )

    citation_map = getattr(report, "citation_map", None)
    if isinstance(citation_map, dict):
        for token in _CITE_TOKEN.findall(raw_markdown):
            if token in by_id:
                continue
            mapped_url = citation_map.get(token)
            if isinstance(mapped_url, str) and mapped_url.strip():
                next_index = len(references) + 1
                md_url = _escape_md_url(mapped_url)
                by_id[token] = (next_index, md_url)
                references.append(
                    {
                        "index": str(next_index),
                        "title": md_url or f"Source {next_index}",
                        "url": md_url,
                        "publisher": "",
                        "domain": "",
                    }
                )

    def _replace_token(match: re.Match[str]) -> str:
        token = match.group(1)
        resolved = by_id.get(token)
        if resolved is None:
            return match.group(0)
        index, md_url = resolved
        if md_url:
            return f"[{index}]({md_url})"
        return f"[{index}]"

    resolved_body = _CITE_TOKEN.sub(_replace_token, raw_markdown).rstrip()
    if not references:
        return f"{resolved_body}\n" if resolved_body else ""

    ref_lines = ["## References", ""]
    for ref in references:
        label = _escape_md_label(ref["title"]) or f"Source {ref['index']}"
        link = f"[{label}]({ref['url']})" if ref["url"] else label
        publisher = ref["publisher"].strip()
        domain = ref["domain"].strip()
        if publisher and domain and publisher.lower() != domain.lower():
            attribution = f"{publisher} (`{domain}`)"
        elif publisher:
            attribution = publisher
        elif domain:
            attribution = f"`{domain}`"
        else:
            attribution = ""
        suffix = f" — {attribution}" if attribution else ""
        ref_lines.append(f"{ref['index']}. {link}{suffix}")

    if resolved_body:
        return f"{resolved_body}\n\n" + "\n".join(ref_lines) + "\n"
    return "\n".join(ref_lines) + "\n"


def _report_critic_summary(
    tasks: list[ResearchTask],
    evidence: list[Evidence],
    sources: list[Source],
) -> dict[str, object] | None:
    critic_task = _critic_task(tasks)
    if critic_task is None and not evidence:
        return None
    judgments = _judgments(critic_task)
    by_judgment = {str(item["evidenceId"]): item for item in judgments}
    sources_by_id = {source.id: source for source in sources}

    supported = 0
    snippet_only = 0
    unsupported = 0
    supports = 0
    contradicts = 0
    unclear = 0
    gaps: list[dict[str, str]] = []

    for item in _ordered_evidence(evidence):
        if item.support_status == "supported":
            supported += 1
        elif item.support_status == "snippet_only":
            snippet_only += 1
        elif item.support_status == "unsupported":
            unsupported += 1
        judgment = by_judgment.get(str(item.id))
        semantic = judgment.get("semanticSupport") if judgment else None
        if semantic == "supports":
            supports += 1
        elif semantic == "contradicts":
            contradicts += 1
        elif semantic == "unclear":
            unclear += 1
        if semantic in {"contradicts", "unclear"}:
            src = sources_by_id.get(item.source_id)
            gaps.append(
                {
                    "evidenceId": str(item.id),
                    "semanticSupport": semantic,
                    "claim": _public_text(item.claim),
                    "sourceTitle": _public_text(src.title) if src is not None else "",
                }
            )

    issues: list[str] = []
    summary = ""
    if critic_task is not None and isinstance(critic_task.output_json, dict):
        raw_summary = critic_task.output_json.get("summary")
        if isinstance(raw_summary, str):
            summary = scrub_secrets(raw_summary)
        raw_issues = critic_task.output_json.get("unresolved")
        if isinstance(raw_issues, list):
            issues = [scrub_secrets(str(entry)) for entry in raw_issues if str(entry).strip()]
    if not summary and critic_task is not None:
        summary = scrub_secrets(_summary(critic_task))

    return {
        "summary": summary,
        "issues": issues,
        "verdictCounts": {
            "supported": supported,
            "snippetOnly": snippet_only,
            "unsupported": unsupported,
            "supports": supports,
            "contradicts": contradicts,
            "unclear": unclear,
        },
        "gaps": gaps,
    }


def _scrub_blocks(blocks: object) -> list[dict[str, object]]:
    if not isinstance(blocks, list):
        return []
    cleaned: list[dict[str, object]] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        copied = dict(block)
        for key in ("text", "title", "body", "caption"):
            value = copied.get(key)
            if isinstance(value, str):
                copied[key] = scrub_secrets(value)
        for key in ("items", "columns"):
            values = copied.get(key)
            if isinstance(values, list):
                copied[key] = [
                    scrub_secrets(entry) if isinstance(entry, str) else entry
                    for entry in values
                ]
        rows = copied.get("rows")
        if isinstance(rows, list):
            copied["rows"] = [
                [
                    scrub_secrets(cell) if isinstance(cell, str) else cell
                    for cell in row
                ]
                if isinstance(row, list)
                else row
                for row in rows
            ]
        cleaned.append(copied)
    return cleaned


def _public_source_tool_call(tc: dict[str, object]) -> dict[str, object]:
    """Minimal, non-sensitive telemetry for shared report citation drawers."""

    return {
        "id": str(tc["id"]),
        "taskId": str(tc["taskId"]),
        "attempt": int(tc["attempt"]),
        "toolName": str(tc["toolName"]),
        "status": str(tc["status"]),
        "rawStatus": str(tc["rawStatus"]),
        "query": (
            _public_text(str(tc["query"]))
            if tc.get("toolName") == "web_search" and isinstance(tc.get("query"), str)
            else None
        ),
        "url": tc.get("url") if tc.get("toolName") == "fetch_page" else None,
        "expression": None,
        "target": _public_text(str(tc.get("target") or "")),
        "latencyMs": tc.get("latencyMs"),
        "retryCount": int(tc.get("retryCount") or 0),
        "cacheHits": int(tc.get("cacheHits") or 0),
        "policyBlocked": False,
        "errorClass": None,
        "errorMessage": None,
        "createdAt": str(tc.get("createdAt") or ""),
        "committedAt": tc.get("committedAt"),
    }


def present_share_status(
    run_id: uuid.UUID,
    share_link: ReportShareLink | None,
    *,
    shareable: bool,
) -> dict[str, object]:
    if share_link is None or share_link.revoked_at is not None:
        return {
            "runId": str(run_id),
            "shareable": shareable,
            "active": False,
            "share": None,
        }
    return {
        "runId": str(run_id),
        "shareable": shareable,
        "active": True,
        "share": {
            "id": str(share_link.id),
            "token": share_link.token,
            "sharePath": f"/share/{share_link.token}",
            "createdAt": _iso(share_link.created_at),
        },
    }


def present_shared_report(
    share_link: ReportShareLink,
    run: ResearchRun,
    report: Report,
    sources: list[Source],
    *,
    tasks: list[ResearchTask],
    evidence: list[Evidence],
    tool_calls: list[ToolCall],
    approval: Approval | None,
    demo_mode: bool,
) -> dict[str, object]:
    """Sanitized public read-only report payload with zero account, session, or private run data."""

    stored = report.structured_sections
    ordered_sources = _ordered_sources(sources)
    ordered_ev = _ordered_evidence(evidence)
    tasks_by_id = {task.id: task for task in tasks}
    critic_task = _critic_task(tasks)
    judgments_by_id = {str(item["evidenceId"]): item for item in _judgments(critic_task)}
    evidence_by_source: dict[uuid.UUID, list[Evidence]] = {}
    for item in ordered_ev:
        evidence_by_source.setdefault(item.source_id, []).append(item)
    presented_by_task: dict[str, list[dict[str, object]]] = {}
    for call in _ordered_tool_calls(tool_calls):
        presented_by_task.setdefault(call.task_id, []).append(
            _public_source_tool_call(present_tool_call(call))
        )

    source_payloads: list[dict[str, object]] = []
    for source in ordered_sources:
        row: dict[str, object] = {
            "id": str(source.id),
            "title": _public_text(source.title),
            "domain": source.domain,
            "url": sanitize_url(source.url),
            "publisher": _public_text(source.publisher),
            "retrievedAt": _iso(source.retrieved_at) or "",
            "excerpt": _public_text(source.excerpt),
        }
        provenance = _source_provenance(
            source,
            evidence_by_source.get(source.id, []),
            tasks_by_id,
            judgments_by_id,
            presented_by_task,
        )
        evidence_rows = provenance.get("evidence")
        if isinstance(evidence_rows, list):
            cleaned_evidence: list[dict[str, object]] = []
            for item in evidence_rows:
                if not isinstance(item, dict):
                    continue
                copied = dict(item)
                if isinstance(copied.get("claim"), str):
                    copied["claim"] = _public_text(str(copied["claim"]))
                if isinstance(copied.get("passage"), str):
                    copied["passage"] = _public_text(str(copied["passage"]))
                cleaned_evidence.append(copied)
            provenance["evidence"] = cleaned_evidence
        if isinstance(provenance.get("searchQuery"), str):
            provenance["searchQuery"] = _public_text(str(provenance["searchQuery"]))
        if isinstance(provenance.get("taskTitle"), str):
            provenance["taskTitle"] = _public_text(str(provenance["taskTitle"]))
        row["provenance"] = provenance
        source_payloads.append(row)

    safe_config = _safe_run_config(run)
    model = safe_config.get("model") if isinstance(safe_config.get("model"), str) else None
    raw_limitations = stored.get("limitations")
    limitations = (
        [scrub_secrets(str(line)) for line in raw_limitations if str(line).strip()]
        if isinstance(raw_limitations, list)
        else []
    )
    return {
        "sharedAt": _iso(share_link.created_at),
        "question": _public_text(run.question),
        "title": _public_text(str(stored.get("title") or "")),
        "summary": _public_text(str(stored.get("summary") or "")),
        "generatedAt": _iso(report.created_at),
        "completedAt": _iso(run.completed_at),
        "model": model,
        "demoMode": demo_mode,
        "citationCoverage": stored.get("citationCoverage") or {"cited": 0, "claims": 0},
        "outline": stored.get("outline") or _OUTLINE,
        "blocks": _scrub_blocks(stored.get("blocks")),
        "sources": source_payloads,
        "limitations": limitations,
        "critic": _report_critic_summary(tasks, ordered_ev, ordered_sources),
        "approvalAudit": _report_approval_audit(approval) if approval is not None else None,
    }


def present_report(
    run: ResearchRun,
    report: object,
    sources: list[Source],
    *,
    tasks: list[ResearchTask] | None = None,
    evidence: list[Evidence] | None = None,
    tool_calls: list[ToolCall] | None = None,
    approval: Approval | None = None,
    parent_run: ResearchRun | None = None,
    follow_ups: Sequence[ResearchRun] | None = None,
) -> dict[str, object]:
    stored = report.structured_sections
    ordered_sources = _ordered_sources(sources)
    include_provenance = tasks is not None or evidence is not None
    source_payloads: list[dict[str, object]] = []
    critic_summary: dict[str, object] | None = None
    if include_provenance:
        task_list = tasks or []
        ordered_ev = _ordered_evidence(evidence or [])
        tasks_by_id = {task.id: task for task in task_list}
        critic_task = _critic_task(task_list)
        judgments_by_id = {str(item["evidenceId"]): item for item in _judgments(critic_task)}
        evidence_by_source: dict[uuid.UUID, list[Evidence]] = {}
        for item in ordered_ev:
            evidence_by_source.setdefault(item.source_id, []).append(item)
        presented_by_task: dict[str, list[dict[str, object]]] = {}
        for call in _ordered_tool_calls(tool_calls or []):
            presented_by_task.setdefault(call.task_id, []).append(present_tool_call(call))
        for source in ordered_sources:
            row: dict[str, object] = _source_json(source)
            row["provenance"] = _source_provenance(
                source,
                evidence_by_source.get(source.id, []),
                tasks_by_id,
                judgments_by_id,
                presented_by_task,
            )
            source_payloads.append(row)
        critic_summary = _report_critic_summary(task_list, ordered_ev, ordered_sources)
    else:
        source_payloads = [_source_json(source) for source in ordered_sources]

    parent_run_id = getattr(run, "parent_run_id", None)
    payload: dict[str, object] = {
        "runId": str(run.id),
        "parentRunId": str(parent_run_id) if parent_run_id is not None else None,
        "title": stored["title"],
        "summary": stored["summary"],
        "generatedAt": _iso(report.created_at),
        "citationCoverage": stored["citationCoverage"],
        "outline": stored["outline"],
        "blocks": stored["blocks"],
        "sources": source_payloads,
        "limitations": stored["limitations"],
    }
    if critic_summary is not None:
        payload["critic"] = critic_summary
    if approval is not None:
        payload["approvalAudit"] = _report_approval_audit(approval)
    if parent_run is not None:
        payload["parentRun"] = _lineage_ref(parent_run)
    if follow_ups is not None:
        payload["followUps"] = [_lineage_ref(child) for child in follow_ups]
    follow_up_context = extract_follow_up_context(run.configuration)
    if follow_up_context is not None:
        payload["followUpContext"] = follow_up_context
    return payload


def present_trace(
    run: ResearchRun,
    tasks: list[ResearchTask],
    tool_calls: list[ToolCall],
    sources: list[Source],
    evidence: list[Evidence],
    approvals: list[Approval],
    report: Report | None = None,
) -> dict[str, object]:
    """Complete, secret-free execution lineage from question to report citations."""

    labels = frontend_status(run.status)
    ordered_tasks = _ordered_tasks(tasks)
    ordered_calls = _ordered_tool_calls(tool_calls)
    ordered_sources = _ordered_sources(sources)
    ordered_evidence = _ordered_evidence(evidence)
    ordered_approvals = _ordered_approvals(approvals)

    tasks_by_id = {task.id: task for task in ordered_tasks}
    critic_task = _critic_task(ordered_tasks)
    judgments_by_id = {str(item["evidenceId"]): item for item in _judgments(critic_task)}

    presented_calls = [present_tool_call(call) for call in ordered_calls]
    calls_by_task: dict[str, list[dict[str, object]]] = {}
    for tc in presented_calls:
        calls_by_task.setdefault(str(tc["taskId"]), []).append(tc)

    evidence_by_task: dict[str, list[Evidence]] = {}
    evidence_by_source: dict[uuid.UUID, list[Evidence]] = {}
    for item in ordered_evidence:
        evidence_by_task.setdefault(item.task_id, []).append(item)
        evidence_by_source.setdefault(item.source_id, []).append(item)

    plan_approvals = [
        item for item in ordered_approvals if getattr(item, "gate_type", "evidence") == "plan"
    ]
    approved_plan = next(
        (item for item in reversed(plan_approvals) if item.status == "approved"),
        None,
    )
    latest_plan = approved_plan or (plan_approvals[-1] if plan_approvals else None)
    proposed_tasks: list[dict[str, object]] = []
    if latest_plan is not None and isinstance(getattr(latest_plan, "proposed_payload_json", None), dict):
        raw_proposed = latest_plan.proposed_payload_json.get("tasks")
        if isinstance(raw_proposed, list):
            for entry in raw_proposed:
                if isinstance(entry, dict):
                    proposed_tasks.append(sanitize_mapping(entry))
    executed_tasks = [
        {
            "id": task.id,
            "taskType": task.task_type,
            "title": scrub_secrets(task.title),
            "question": scrub_secrets(task.question),
            "dependencies": list(task.dependencies),
        }
        for task in ordered_tasks
    ]
    if not proposed_tasks:
        proposed_tasks = list(executed_tasks)

    plan_decision = (
        sanitize_mapping(approved_plan.decision_payload_json)
        if approved_plan is not None and isinstance(approved_plan.decision_payload_json, dict)
        else {}
    )
    allowed_domains, blocked_domains = domain_policy_from_config(dict(run.configuration))
    seed_urls, seed_documents = seed_sources_from_config(dict(run.configuration))
    replan_count = sum(1 for item in plan_approvals if item.status == "revised")

    evidence_approvals = [
        item for item in ordered_approvals if getattr(item, "gate_type", "evidence") == "evidence"
    ]
    approved_evidence = next(
        (item for item in reversed(evidence_approvals) if item.status == "approved"),
        None,
    )
    approved_ev_decision = (
        sanitize_mapping(approved_evidence.decision_payload_json)
        if approved_evidence is not None
        and isinstance(approved_evidence.decision_payload_json, dict)
        else {}
    )
    excluded_source_ids = {
        str(val)
        for val in (
            approved_ev_decision.get("excludedSourceIds")
            if isinstance(approved_ev_decision.get("excludedSourceIds"), list)
            else []
        )
    }
    excluded_evidence_ids = {
        str(val)
        for val in (
            approved_ev_decision.get("excludedEvidenceIds")
            if isinstance(approved_ev_decision.get("excludedEvidenceIds"), list)
            else []
        )
    }

    try:
        tier = parse_run_config(dict(run.configuration)).budget
    except Exception:
        tier = "standard"
    tool_call_cap = TOOL_CALL_CAPS.get(tier, TOOL_CALL_CAPS["standard"])
    total_retries = sum(int(tc["retryCount"]) for tc in presented_calls)

    trace_tasks: list[dict[str, object]] = []
    for task in ordered_tasks:
        task_ev = evidence_by_task.get(task.id, [])
        task_source_ids = {item.source_id for item in task_ev}
        task_row: dict[str, object] = {
            "id": task.id,
            "taskType": task.task_type,
            "title": scrub_secrets(task.title),
            "question": scrub_secrets(task.question),
            "dependencies": list(task.dependencies),
            "status": task.status,
            "worker": _WORKER.get(task.assigned_worker, task.assigned_worker),
            "attempt": int(task.attempt_count),
            "maxAttempts": int(task.max_attempts),
            "createdAt": _iso(task.created_at) or "",
            "startedAt": _iso(task.started_at),
            "completedAt": _iso(task.completed_at),
            "durationMs": _task_duration(task),
            "summary": scrub_secrets(_summary(task)),
            "toolCallCount": len(calls_by_task.get(task.id, [])),
            "sourceCount": len(task_source_ids),
            "evidenceCount": len(task_ev),
        }
        if isinstance(task.error_json, dict) and "class" in task.error_json:
            task_row["error"] = {
                "class": str(task.error_json["class"]),
                "message": sanitize_error_message(str(task.error_json.get("message") or "")),
            }
        trace_tasks.append(task_row)

    trace_sources: list[dict[str, object]] = []
    for source in ordered_sources:
        linked = evidence_by_source.get(source.id, [])
        producing_task_ids: list[str] = []
        for item in linked:
            if item.task_id not in producing_task_ids:
                producing_task_ids.append(item.task_id)
        trace_sources.append(
            {
                "id": str(source.id),
                "title": scrub_secrets(source.title),
                "domain": source.domain,
                "url": sanitize_url(source.url),
                "publisher": scrub_secrets(source.publisher),
                "retrievedAt": _iso(source.retrieved_at) or "",
                "excerpt": scrub_secrets(source.excerpt),
                "fetchStatus": source.fetch_status,
                "excluded": str(source.id) in excluded_source_ids,
                "producingTaskIds": producing_task_ids,
                **(
                    {
                        "origin": "seed",
                        "seedKind": (source.metadata_json or {}).get("seed_kind"),
                        "filename": (source.metadata_json or {}).get("filename"),
                    }
                    if isinstance(source.metadata_json, dict) and source.metadata_json.get("seed_source") is True
                    else {}
                ),
            }
        )

    trace_evidence: list[dict[str, object]] = []
    for item in ordered_evidence:
        judgment = judgments_by_id.get(str(item.id))
        ev_row: dict[str, object] = {
            "id": str(item.id),
            "taskId": item.task_id,
            "sourceId": str(item.source_id),
            "claim": scrub_secrets(item.claim),
            "passage": scrub_secrets(item.passage),
            "evidenceType": item.evidence_type,
            "supportStatus": item.support_status,
            "excluded": str(item.id) in excluded_evidence_ids,
            "createdAt": _iso(item.created_at) or "",
        }
        if judgment is not None and "semanticSupport" in judgment:
            ev_row["semanticSupport"] = judgment["semanticSupport"]
        trace_evidence.append(ev_row)

    trace_citations: list[dict[str, object]] = []
    if report is not None:
        citation_counts = _report_citation_counts(report)
        pinned_source_ids = (
            set(approved_evidence.snapshot_source_ids)
            if approved_evidence is not None and approved_evidence.snapshot_source_ids is not None
            else None
        )
        pinned_evidence_ids = (
            set(approved_evidence.snapshot_evidence_ids)
            if approved_evidence is not None and approved_evidence.snapshot_evidence_ids is not None
            else None
        )
        report_sources = [
            source
            for source in ordered_sources
            if str(source.id) not in excluded_source_ids
            and (pinned_source_ids is None or str(source.id) in pinned_source_ids)
        ]
        for index, source in enumerate(report_sources, start=1):
            sid = str(source.id)
            linked = [
                item
                for item in evidence_by_source.get(source.id, [])
                if str(item.id) not in excluded_evidence_ids
                and (pinned_evidence_ids is None or str(item.id) in pinned_evidence_ids)
            ]
            producing_ids: list[str] = []
            for item in linked:
                if item.task_id not in producing_ids:
                    producing_ids.append(item.task_id)
            search_query, matched_calls = _matching_source_tool_calls(
                source, producing_ids, calls_by_task
            )
            producing_tasks: list[dict[str, object]] = []
            for tid in producing_ids:
                task_obj = tasks_by_id.get(tid)
                task_query = next(
                    (
                        str(tc["query"])
                        for tc in calls_by_task.get(tid, [])
                        if tc["toolName"] == "web_search" and tc.get("query")
                    ),
                    None,
                )
                producing_tasks.append(
                    {
                        "id": tid,
                        "title": scrub_secrets(task_obj.title) if task_obj is not None else tid,
                        "question": scrub_secrets(task_obj.question) if task_obj is not None else "",
                        "status": task_obj.status if task_obj is not None else "unknown",
                        "searchQuery": task_query,
                    }
                )
            ev_entries: list[dict[str, object]] = []
            for item in linked:
                judgment = judgments_by_id.get(str(item.id))
                entry: dict[str, object] = {
                    "id": str(item.id),
                    "taskId": item.task_id,
                    "claim": scrub_secrets(item.claim),
                    "passage": scrub_secrets(item.passage),
                    "evidenceType": item.evidence_type,
                    "supportStatus": item.support_status,
                }
                if judgment is not None and "semanticSupport" in judgment:
                    entry["semanticSupport"] = judgment["semanticSupport"]
                ev_entries.append(entry)
            trace_citations.append(
                {
                    "index": index,
                    "sourceId": sid,
                    "citedCount": citation_counts.get(sid, 0),
                    "searchQuery": search_query,
                    "source": {
                        "id": sid,
                        "title": scrub_secrets(source.title),
                        "domain": source.domain,
                        "url": sanitize_url(source.url),
                        "publisher": scrub_secrets(source.publisher),
                        "retrievedAt": _iso(source.retrieved_at) or "",
                        "fetchStatus": source.fetch_status,
                        "excerpt": scrub_secrets(source.excerpt),
                    },
                    "evidence": ev_entries,
                    "tasks": producing_tasks,
                    "toolCalls": matched_calls,
                }
            )

    parent_run_id = getattr(run, "parent_run_id", None)
    follow_up_context = extract_follow_up_context(run.configuration)
    run_payload: dict[str, object] = {
        "id": str(run.id),
        "parentRunId": str(parent_run_id) if parent_run_id is not None else None,
        "question": scrub_secrets(run.question),
        "status": labels.status,
        "backendStatus": run.status,
        "phase": run.current_phase or labels.phase,
        "errorSummary": (
            sanitize_error_message(run.error_summary) if run.error_summary else None
        ),
        "config": _safe_run_config(run),
        "caps": {
            "toolCallCap": tool_call_cap,
            "iterationCap": ITERATION_CAP,
        },
        "metrics": {
            "toolCalls": int(run.tool_call_count),
            "toolCallCap": tool_call_cap,
            "iterations": int(run.iteration_count),
            "iterationCap": ITERATION_CAP,
            "retries": total_retries,
        },
        "createdAt": _iso(run.created_at),
        "startedAt": _iso(run.started_at),
        "updatedAt": _iso(run.updated_at),
        "completedAt": _iso(run.completed_at),
        "durationMs": _duration_ms(run),
        "hasReport": report is not None or run.final_report_id is not None,
    }
    if follow_up_context is not None:
        run_payload["followUpContext"] = follow_up_context

    return {
        "run": run_payload,
        "plan": {
            "proposedTasks": proposed_tasks,
            "executedTasks": executed_tasks,
            "diff": (
                plan_decision.get("diff")
                if isinstance(plan_decision.get("diff"), dict)
                else None
            ),
            "preDecisionPlanHash": (
                str(plan_decision["preDecisionPlanHash"])
                if isinstance(plan_decision.get("preDecisionPlanHash"), str)
                else None
            ),
            "effectivePlanHash": (
                str(plan_decision["effectivePlanHash"])
                if isinstance(plan_decision.get("effectivePlanHash"), str)
                else (
                    str(approved_plan.plan_snapshot_hash)
                    if approved_plan is not None and approved_plan.plan_snapshot_hash
                    else None
                )
            ),
            "replanCount": replan_count,
            "guardrails": {
                "allowedDomains": allowed_domains,
                "blockedDomains": blocked_domains,
            },
            "seedUrls": seed_urls,
            "seedDocuments": [
                {
                    key: item[key]
                    for key in ("id", "filename", "mediaType", "charCount", "pageCount", "title")
                    if key in item and item[key] is not None
                }
                for item in seed_documents
            ],
        },
        "tasks": trace_tasks,
        "toolCalls": presented_calls,
        "sources": trace_sources,
        "evidence": trace_evidence,
        "approvals": [_approval_audit_entry(item) for item in ordered_approvals],
        "citations": trace_citations,
    }


def _metrics(run: ResearchRun, *, demo_mode: bool, retries: int) -> dict[str, object]:
    estimate = None if demo_mode or run.cost_estimate is None else str(run.cost_estimate)
    try:
        tier = parse_run_config(dict(run.configuration)).budget
    except Exception:
        tier = "standard"
    return {
        "toolCalls": run.tool_call_count,
        "toolCallCap": TOOL_CALL_CAPS.get(tier, TOOL_CALL_CAPS["standard"]),
        "iterations": run.iteration_count,
        "iterationCap": ITERATION_CAP,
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
