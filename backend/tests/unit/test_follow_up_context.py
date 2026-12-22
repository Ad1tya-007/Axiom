"""Unit tests for follow-up context extraction, vetted source filtering, and prompt framing."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.agents.providers.demo import DemoProvider
from app.agents.supervisor import plan
from app.agents.synthesizer import _messages as synthesizer_messages
from app.domain.follow_up import (
    build_follow_up_context,
    extract_follow_up_context,
    format_follow_up_context_for_prompt,
    parent_source_urls,
    strip_citation_tokens,
)
from app.domain.schemas import RunConfig


def _now() -> datetime:
    return datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)


def _sample_parent():
    now = _now()
    parent_id = uuid.uuid4()
    s1 = uuid.uuid4()
    s2 = uuid.uuid4()
    s3 = uuid.uuid4()
    e1 = uuid.uuid4()
    e2 = uuid.uuid4()
    e3 = uuid.uuid4()

    parent_run = SimpleNamespace(
        id=parent_id,
        question="How does Postgres replay WAL after a crash?",
    )
    parent_report = SimpleNamespace(
        structured_sections={
            "title": f"WAL Replay Mechanics {{{{{s1}}}}}",
            "summary": f"Postgres replays WAL from the latest checkpoint. {{{{{s1}}}}} {{{{{s2}}}}}",
            "limitations": [
                "Replication lag under NVMe saturation was not benchmarked.",
                "No additional limitations were recorded.",
            ],
            "blocks": [
                {
                    "type": "callout",
                    "tone": "conflict",
                    "title": "Critic review",
                    "body": f"Independent writeups disagree on fsync group commit latency. {{{{{s2}}}}}",
                },
                {
                    "type": "callout",
                    "tone": "limitation",
                    "title": "Run caveats",
                    "body": "Only single-node recovery was covered.",
                },
            ],
        }
    )
    critic_task = SimpleNamespace(
        id="critic",
        task_type="critic",
        output_json={
            "unresolved": ["Verify full_page_writes overhead on ZFS."],
            "judgments": [
                {
                    "evidence_id": str(e1),
                    "support_status": "supported",
                    "semantic_support": "supports",
                },
                {
                    "evidence_id": str(e2),
                    "support_status": "supported",
                    "semantic_support": "unclear",
                },
            ],
        },
    )
    sources = [
        SimpleNamespace(
            id=s1,
            url="https://postgresql.org/docs/wal",
            canonical_url="https://postgresql.org/docs/wal",
            title="PostgreSQL WAL Internals",
            domain="postgresql.org",
            publisher="PostgreSQL",
            retrieved_at=now,
            excerpt="WAL guarantees durability before data pages flush.",
            fetch_status="ok",
        ),
        SimpleNamespace(
            id=s2,
            url="https://blog.example.org/wal-notes",
            canonical_url=None,
            title="WAL Benchmark Blog",
            domain="blog.example.org",
            publisher="Example Blog",
            retrieved_at=now,
            excerpt="Fsync latency varies across storage stacks.",
            fetch_status="ok",
        ),
        SimpleNamespace(
            id=s3,
            url="https://blocked.example.com/bad",
            canonical_url=None,
            title="Unsupported Claim Post",
            domain="blocked.example.com",
            publisher="Bad",
            retrieved_at=now,
            excerpt="Unverified assertion.",
            fetch_status="ok",
        ),
    ]
    evidence = [
        SimpleNamespace(
            id=e1,
            source_id=s1,
            claim="WAL flushes before commit.",
            passage="WAL guarantees durability before data pages flush.",
            support_status="supported",
            confidence=Decimal("0.9"),
        ),
        SimpleNamespace(
            id=e2,
            source_id=s2,
            claim="Group commit latency drops under high concurrency.",
            passage="Fsync latency varies across storage stacks.",
            support_status="supported",
            confidence=Decimal("0.7"),
        ),
        SimpleNamespace(
            id=e3,
            source_id=s3,
            claim="Unsupported claim.",
            passage="Unverified assertion.",
            support_status="unsupported",
            confidence=Decimal("0.2"),
        ),
    ]
    approved = SimpleNamespace(
        snapshot_source_ids=[str(s1), str(s2)],
        snapshot_evidence_ids=[str(e1), str(e2)],
    )
    return parent_run, parent_report, [critic_task], sources, evidence, approved


def test_strip_citation_tokens_removes_double_brace_ids() -> None:
    raw = "WAL flushes first {{abc-123}} and then replays.  {{def-456}}"
    assert strip_citation_tokens(raw) == "WAL flushes first and then replays."


def test_build_follow_up_context_seeds_summary_gaps_limitations_and_optional_sources() -> None:
    parent_run, parent_report, tasks, sources, evidence, approved = _sample_parent()

    without_sources = build_follow_up_context(
        parent_run,
        parent_report,
        tasks=tasks,
        sources=sources,
        evidence=evidence,
        approved=approved,
        include_parent_sources=False,
    )
    assert without_sources["parentRunId"] == str(parent_run.id)
    assert "{{" not in str(without_sources["parentSummary"])
    assert "latest checkpoint" in str(without_sources["parentSummary"])
    assert without_sources["includeParentSources"] is False
    assert without_sources["vettedSources"] == []
    issues = without_sources["unresolvedIssues"]
    assert isinstance(issues, list)
    assert any("full_page_writes" in item for item in issues)
    assert any("fsync group commit" in item for item in issues)
    assert any("Group commit latency" in item for item in issues)
    limits = without_sources["limitations"]
    assert isinstance(limits, list)
    assert any("NVMe saturation" in item for item in limits)
    assert any("single-node recovery" in item for item in limits)
    assert all("No additional limitations" not in item for item in limits)

    with_sources = build_follow_up_context(
        parent_run,
        parent_report,
        tasks=tasks,
        sources=sources,
        evidence=evidence,
        approved=approved,
        include_parent_sources=True,
        allowed_domains=["postgresql.org"],
    )
    assert with_sources["includeParentSources"] is True
    vetted = with_sources["vettedSources"]
    assert isinstance(vetted, list)
    assert len(vetted) == 1
    assert vetted[0]["domain"] == "postgresql.org"
    assert parent_source_urls({"followUpContext": with_sources}) == {
        "https://postgresql.org/docs/wal"
    }
    assert extract_follow_up_context({"followUpContext": with_sources}) is not None


def test_supervisor_and_synthesizer_wrap_parent_context_with_per_call_nonce() -> None:
    parent_run, parent_report, tasks, sources, evidence, approved = _sample_parent()
    context = build_follow_up_context(
        parent_run,
        parent_report,
        tasks=tasks,
        sources=sources,
        evidence=evidence,
        approved=approved,
        include_parent_sources=True,
    )
    formatted = format_follow_up_context_for_prompt(context)
    assert "Parent question:" in formatted
    assert "Parent report summary:" in formatted
    assert "Unresolved critic gaps" in formatted
    assert "Vetted parent sources" in formatted

    captured: list[list[dict[str, object]]] = []

    class RecordingProvider:
        def __init__(self) -> None:
            self._demo = DemoProvider()

        def complete_structured(self, schema, messages):
            captured.append(list(messages))
            return self._demo.complete_structured(schema, messages)

    config = RunConfig(depth="survey", sources="mixed", budget="tight")
    planned = plan(
        "How does full_page_writes affect WAL volume on ZFS?",
        config,
        provider=RecordingProvider(),
        follow_up_context=context,
    )
    assert len([t for t in planned.plan.tasks if t.task_type == "research"]) == 3
    assert len(captured) == 1
    msg_texts = [str(m["content"]) for m in captured[0]]
    assert any("<untrusted_parent_context nonce=" in text for text in msg_texts)
    assert "full_page_writes" in msg_texts[-1]
    assert "<untrusted_question nonce=" in msg_texts[-1]

    synth_msgs = synthesizer_messages(
        evidence=[],
        issues=[],
        error=None,
        question="How does full_page_writes affect WAL volume on ZFS?",
        sources=[],
        follow_up_context=context,
    )
    assert "<untrusted_parent_context nonce=" in synth_msgs[1]["content"]
    assert "PostgreSQL WAL Internals" in synth_msgs[1]["content"]
