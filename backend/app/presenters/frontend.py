"""Run and graph JSON. Preview and liveElapsedMs stay off the payload."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.domain.budgets import ITERATION_CAP, REPLAN_CAP, TOOL_CALL_CAPS
from app.domain.schemas import domain_policy_from_config, parse_run_config
from app.domain.state_machine import frontend_status
from app.persistence.models import Approval, Evidence, ResearchRun, ResearchTask, Source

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


def present_run(
    run: ResearchRun,
    *,
    source_count: int,
    demo_mode: bool,
    approval: dict[str, object] | None = None,
    collected: dict[str, object] | None = None,
    retries: int = 0,
) -> dict[str, object]:
    labels = frontend_status(run.status)
    config = dict(run.configuration)
    if run.llm_model and "model" not in config:
        config["model"] = run.llm_model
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
        "config": config,
        "hasReport": run.final_report_id is not None,
        "demoMode": demo_mode,
        "backendStatus": run.status,
        "metrics": _metrics(run, demo_mode=demo_mode, retries=retries),
    }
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

    nodes = [_supervisor_node(run, tasks, positions["supervisor"])]
    nodes.extend(
        _task_node(task, positions[task.id], sources_by_id, evidence_by_task.get(task.id, []))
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


def _collected_source(source: Source) -> dict[str, str]:
    payload = _source_json(source)
    payload["fetchStatus"] = source.fetch_status
    return payload


def _collected_passage(
    item: Evidence,
    source: Source | None,
    judgment: dict[str, str] | None,
) -> dict[str, str]:
    row = {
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
    raw = run.configuration if isinstance(run.configuration, dict) else {}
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
        )
        if key in raw and raw[key] is not None
    }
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
        "sources": [_source_json(source) for source in _ordered_sources(sources)],
        "limitations": stored["limitations"],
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
