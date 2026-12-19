"""Unit tests for approval activity formatting and deterministic presentation ordering."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

from app.events.publisher import activity
from app.presenters.frontend import present_graph, present_report


def test_approval_lifecycle_activity_messages_and_severities() -> None:
    when = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)

    submit = activity(
        SimpleNamespace(
            sequence=10,
            event_type="submit_for_approval",
            timestamp=when,
            payload={"from": "RUNNING", "to": "WAITING_APPROVAL"},
            task_id=None,
        ),
        None,
    )
    assert submit["id"] == "10"
    assert submit["severity"] == "warning"
    assert submit["message"] == "Waiting for approval."

    approved = activity(
        SimpleNamespace(
            sequence=11,
            event_type="approve",
            timestamp=when,
            payload={"from": "WAITING_APPROVAL", "to": "SYNTHESIZING"},
            task_id=None,
        ),
        None,
    )
    assert approved["severity"] == "success"
    assert approved["message"] == "Synthesis was approved."

    revised = activity(
        SimpleNamespace(
            sequence=12,
            event_type="revise",
            timestamp=when,
            payload={"from": "WAITING_APPROVAL", "to": "RUNNING", "task_id": "research-1-revision"},
            task_id=None,
        ),
        None,
    )
    assert revised["severity"] == "info"
    assert revised["message"] == "Revision was requested."


def test_present_graph_and_report_sort_sources_and_evidence_deterministically() -> None:
    t1 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 14, 10, 1, tzinfo=timezone.utc)
    s_early = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        title="Early source",
        domain="example.org",
        url="https://example.org/early",
        publisher="example.org",
        retrieved_at=t1,
        excerpt="early excerpt",
        fetch_status="ok",
    )
    s_late = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000002"),
        title="Late source",
        domain="example.org",
        url="https://example.org/late",
        publisher="example.org",
        retrieved_at=t2,
        excerpt="late excerpt",
        fetch_status="ok",
    )
    e_early = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000011"),
        task_id="research-1",
        source_id=s_early.id,
        created_at=t1,
    )
    e_late = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000012"),
        task_id="research-1",
        source_id=s_late.id,
        created_at=t2,
    )
    run = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000099"),
        question="Deterministic reload?",
        status="WAITING_APPROVAL",
        error_summary=None,
        configuration={"depth": "survey"},
    )
    research = SimpleNamespace(
        id="research-1",
        task_type="research",
        title="Research 1",
        question="Q1",
        dependencies=[],
        status="completed",
        attempt_count=1,
        max_attempts=2,
        assigned_worker="researcher",
        started_at=t1,
        completed_at=t2,
        input_json={"question": "Q1"},
        output_json={"summary": "Done"},
        error_json=None,
    )
    critic = SimpleNamespace(
        id="critic",
        task_type="critic",
        title="Critic",
        question="Check",
        dependencies=["research-1"],
        status="completed",
        attempt_count=1,
        max_attempts=2,
        assigned_worker="critic",
        started_at=t1,
        completed_at=t2,
        input_json={"question": "Check"},
        output_json={"summary": "Checked"},
        error_json=None,
    )

    graph_a = present_graph(run, [research, critic], [s_early, s_late], [e_early, e_late])
    graph_b = present_graph(run, [research, critic], [s_late, s_early], [e_late, e_early])
    assert graph_a == graph_b
    research_node = next(node for node in graph_a["nodes"] if node["id"] == "research-1")
    assert [src["id"] for src in research_node["sources"]] == [str(s_early.id), str(s_late.id)]
    critic_node = next(node for node in graph_a["nodes"] if node["id"] == "critic")
    assert critic_node["state"] == "waiting_approval"

    report_row = SimpleNamespace(
        created_at=t2,
        structured_sections={
            "title": "Report",
            "summary": "Summary",
            "citationCoverage": {"cited": 1, "claims": 1},
            "outline": [],
            "blocks": [],
            "limitations": [],
        },
    )
    rep_a = present_report(run, report_row, [s_early, s_late])
    rep_b = present_report(run, report_row, [s_late, s_early])
    assert rep_a == rep_b
    assert [src["id"] for src in rep_a["sources"]] == [str(s_early.id), str(s_late.id)]


def test_enriched_tool_and_audit_activity_messages_are_secret_free_and_compatible() -> None:
    when = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    secret = "sk-" + "secretkey999"

    completed = activity(
        SimpleNamespace(
            sequence=20,
            event_type="tool.completed",
            timestamp=when,
            payload={
                "tool_name": "web_search",
                "target": f"postgres wal {secret}",
                "latency_ms": 35,
                "retry_count": 1,
            },
            task_id="research-1",
        ),
        "WAL durability",
    )
    assert "web_search" in completed["message"]
    assert "35ms" in completed["message"]
    assert "1 retry" in completed["message"]
    assert secret not in completed["message"]
    assert not completed["message"].endswith("finished.")

    replayed = activity(
        SimpleNamespace(
            sequence=21,
            event_type="tool.replayed",
            timestamp=when,
            payload={
                "tool_name": "fetch_page",
                "target": "https://example.org/docs/wal?api_key=topsecret",
                "cache_hit": True,
            },
            task_id="research-1",
        ),
        "WAL durability",
    )
    assert replayed["severity"] == "info"
    assert "cached fetch_page" in replayed["message"]
    assert "topsecret" not in replayed["message"]

    blocked = activity(
        SimpleNamespace(
            sequence=22,
            event_type="tool.failed",
            timestamp=when,
            payload={
                "tool_name": "fetch_page",
                "target": "https://blocked.example/post",
                "policy_blocked": True,
                "message": "Domain 'blocked.example' is blocked by run policy.",
            },
            task_id="research-1",
        ),
        "WAL durability",
    )
    assert blocked["severity"] == "error"
    assert "tool error" in blocked["message"]
    assert "blocked by policy" in blocked["message"]

    plan_approved = activity(
        SimpleNamespace(
            sequence=23,
            event_type="approve_plan",
            timestamp=when,
            payload={"diff": {"added": ["research-4"], "removed": ["research-2"], "modified": [{"taskId": "research-1"}]}},
            task_id=None,
        ),
        None,
    )
    assert plan_approved["severity"] == "success"
    assert "+1 added" in plan_approved["message"]
    assert "-1 removed" in plan_approved["message"]
    assert "1 edited" in plan_approved["message"]

    excluded_approve = activity(
        SimpleNamespace(
            sequence=24,
            event_type="approve",
            timestamp=when,
            payload={"excluded_source_ids": ["src-1"], "excluded_evidence_ids": ["ev-1"]},
            task_id=None,
        ),
        None,
    )
    assert "excluded 1 source" in excluded_approve["message"]

    targeted_revise = activity(
        SimpleNamespace(
            sequence=25,
            event_type="revise",
            timestamp=when,
            payload={"target_task_ids": ["research-1", "research-2"]},
            task_id=None,
        ),
        None,
    )
    assert "research-1, research-2" in targeted_revise["message"]
