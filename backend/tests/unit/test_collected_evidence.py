"""Collected evidence is the stored dossier, not a prompt or a guess."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.presenters.frontend import (
    approval_payload,
    collected_evidence,
    collected_export_payload,
    collected_markdown,
    has_collected_data,
)


def _keys(value: object):
    if isinstance(value, dict):
        yield from value
        for item in value.values():
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_collected_evidence_copies_stored_rows_and_drops_prompts() -> None:
    source_id = uuid4()
    missing_source = uuid4()
    evidence_id = uuid4()
    other_id = uuid4()
    when = datetime(2026, 12, 6, tzinfo=timezone.utc)
    later = datetime(2026, 12, 7, tzinfo=timezone.utc)
    source = SimpleNamespace(
        id=source_id,
        url="https://example.org/docs/checkpoint-replay",
        title="Checkpoint replay after a worker dies",
        domain="example.org",
        publisher="example.org",
        retrieved_at=when,
        excerpt="A completed task is not run again.",
        fetch_status="ok",
        content_hash="secret-hash",
        metadata_json={"authorization": "bearer hidden"},
    )
    research = SimpleNamespace(
        id="research-1",
        task_type="research",
        title="Checkpoint replay after a worker dies",
        question="What does a WAL replay guarantee?",
        status="completed",
        output_json={
            "summary": "Stored passages from fetched pages.",
            "messages": [{"role": "system", "content": "secret prompt"}],
        },
        error_json=None,
    )
    critic = SimpleNamespace(
        id="critic",
        task_type="critic",
        title="Check the evidence",
        question="What does a WAL replay guarantee?",
        status="completed",
        output_json={
            "summary": "Citation check finished. 1 unresolved issues.",
            "unresolved": ["gap"],
            "failed_tasks": ["research-2"],
            "revisions_ignored": [],
            "messages": [{"role": "system", "content": "secret prompt"}],
            "judgments": [
                {
                    "evidence_id": str(evidence_id),
                    "support_status": "supported",
                    "semantic_support": "unclear",
                    "confidence": 0.5,
                },
                {
                    "evidence_id": str(other_id),
                    "support_status": "unsupported",
                    "semantic_support": "contradicts",
                    "confidence": 0.2,
                },
                {"evidence_id": str(uuid4()), "semantic_support": "supports", "confidence": 0.9},
                "not-a-judgment",
            ],
        },
        error_json=None,
    )
    evidence = [
        SimpleNamespace(
            id=evidence_id,
            task_id="research-1",
            source_id=source_id,
            claim="What does a WAL replay guarantee?",
            passage="A completed task is not run again.",
            evidence_type="quote",
            support_status="supported",
            confidence=0.8,
            created_at=when,
        ),
        SimpleNamespace(
            id=other_id,
            task_id="research-2",
            source_id=missing_source,
            claim="A claim with no stored source.",
            passage="This passage has no source row.",
            evidence_type="quote",
            support_status="unsupported",
            confidence=0.1,
            created_at=later,
        ),
    ]

    collected = collected_evidence(
        [research, critic],
        [source],
        evidence,
        unresolved=["gap"],
    )

    assert collected["findings"] == [
        {
            "taskId": "research-1",
            "title": "Checkpoint replay after a worker dies",
            "question": "What does a WAL replay guarantee?",
            "status": "completed",
            "summary": "Stored passages from fetched pages.",
        }
    ]
    assert collected["sources"] == [
        {
            "id": str(source_id),
            "title": "Checkpoint replay after a worker dies",
            "domain": "example.org",
            "url": "https://example.org/docs/checkpoint-replay",
            "publisher": "example.org",
            "retrievedAt": "2026-12-06T00:00:00Z",
            "excerpt": "A completed task is not run again.",
            "fetchStatus": "ok",
        }
    ]
    by_passage = {item["passage"]: item for item in collected["evidence"]}
    linked = by_passage["A completed task is not run again."]
    assert linked["title"] == source.title
    assert linked["semanticSupport"] == "unclear"
    assert "confidence" not in linked
    orphan = by_passage["This passage has no source row."]
    assert orphan["title"] == ""
    assert orphan["url"] == ""
    assert orphan["excerpt"] == ""
    assert orphan["passage"] == "This passage has no source row."
    assert collected["critic"]["summary"].startswith("Citation check finished.")
    assert collected["critic"]["issues"] == ["gap"]
    assert collected["critic"]["failedTasks"] == ["research-2"]
    assert collected["critic"]["gaps"] == [
        {"evidenceId": str(evidence_id), "semanticSupport": "unclear"},
        {"evidenceId": str(other_id), "semanticSupport": "contradicts"},
    ]
    assert "messages" not in set(_keys(collected))
    assert "content_hash" not in set(_keys(collected))
    assert "confidence" not in set(_keys(collected))
    assert "authorization" not in set(_keys(collected))


def test_collected_evidence_is_empty_when_nothing_was_stored() -> None:
    collected = collected_evidence([], [], [], unresolved=[])
    assert collected == {"findings": [], "sources": [], "evidence": [], "critic": None}


def test_approval_payload_keeps_existing_fields() -> None:
    approval = SimpleNamespace(status="pending", reviewer_instruction="")
    bare = approval_payload(approval, ["gap"])
    assert bare["status"] == "pending"
    assert bare["note"] == ""
    assert bare["unresolved"] == ["gap"]
    assert "collected" not in bare
    assert "excludedSourceIds" not in bare
    assert "excludedEvidenceIds" not in bare
    attached = approval_payload(approval, ["gap"], collected={"findings": []})
    assert attached["unresolved"] == ["gap"]
    assert attached["collected"] == {"findings": []}

    resolved = SimpleNamespace(
        status="approved",
        reviewer_instruction="Keep it concise",
        evidence_snapshot_hash="a" * 64,
        decision_payload_json={
            "preDecisionSnapshotHash": "b" * 64,
            "effectiveSnapshotHash": "a" * 64,
            "excludedSourceIds": ["src-2"],
            "excludedEvidenceIds": ["ev-2"],
            "synthesisInstruction": "Keep it concise",
        },
    )
    presented = approval_payload(resolved, [], collected={"findings": [], "sources": [], "evidence": [], "critic": None})
    assert presented["excludedSourceIds"] == ["src-2"]
    assert presented["excludedEvidenceIds"] == ["ev-2"]
    assert set(presented["collected"]) == {"findings", "sources", "evidence", "critic"}


def test_collected_markdown_and_export_include_dossier_without_secrets() -> None:
    source_id = uuid4()
    evidence_id = uuid4()
    when = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    run = SimpleNamespace(
        id=uuid4(),
        question="How does WAL replay guarantee durability?",
        status="FAILED",
        current_phase="Failed",
        error_summary="citation validation failed: missing citation",
        configuration={"depth": "survey", "sources": "primary", "budget": "standard", "secret": "sk-hidden"},
        llm_model="gpt-4.1-mini",
        started_at=when,
        updated_at=when,
        completed_at=when,
    )
    source = SimpleNamespace(
        id=source_id,
        url="https://example.org/docs/wal",
        title="Postgres WAL Replay",
        domain="example.org",
        publisher="PostgreSQL Docs",
        retrieved_at=when,
        excerpt="WAL records are replayed sequentially after a crash.",
        fetch_status="ok",
        content_hash="secret-hash",
        metadata_json={"authorization": "bearer hidden"},
    )
    research = SimpleNamespace(
        id="research-1",
        task_type="research",
        title="Inspect WAL replay",
        question="How are WAL segments replayed?",
        status="completed",
        output_json={
            "summary": "Stored passages from fetched pages.",
            "messages": [{"role": "system", "content": "secret prompt"}],
        },
        error_json=None,
    )
    critic = SimpleNamespace(
        id="critic",
        task_type="critic",
        title="Check the evidence",
        question=run.question,
        status="completed",
        output_json={
            "summary": "Citation check finished. 1 unresolved issues.",
            "unresolved": ["gap in recovery bound"],
            "failed_tasks": ["research-2"],
            "revisions_ignored": [],
            "messages": [{"role": "system", "content": "secret prompt"}],
            "judgments": [
                {
                    "evidence_id": str(evidence_id),
                    "support_status": "supported",
                    "semantic_support": "unclear",
                    "confidence": 0.5,
                }
            ],
        },
        error_json=None,
    )
    ev = SimpleNamespace(
        id=evidence_id,
        task_id="research-1",
        source_id=source_id,
        claim="WAL replay restores committed transactions.",
        passage="WAL records are replayed sequentially after a crash.",
        evidence_type="quote",
        support_status="supported",
        confidence=0.8,
        created_at=when,
    )

    collected = collected_evidence([research, critic], [source], [ev], unresolved=["gap in recovery bound"])
    assert has_collected_data(collected) is True
    assert has_collected_data(collected_evidence([], [], [], unresolved=[])) is False

    md = collected_markdown(run, collected)
    assert "How does WAL replay guarantee durability?" in md
    assert "citation validation failed: missing citation" in md
    assert "Inspect WAL replay" in md
    assert "https://example.org/docs/wal" in md
    assert "PostgreSQL Docs" in md
    assert "WAL records are replayed sequentially after a crash." in md
    assert "gap in recovery bound" in md
    assert "research-2" in md
    assert "secret prompt" not in md
    assert "sk-hidden" not in md
    assert "bearer hidden" not in md
    assert "secret-hash" not in md

    exported = collected_export_payload(run, collected)
    assert exported["run"]["id"] == str(run.id)
    assert exported["run"]["backendStatus"] == "FAILED"
    assert exported["run"]["errorSummary"] == run.error_summary
    assert exported["run"]["config"] == {
        "depth": "survey",
        "sources": "primary",
        "budget": "standard",
        "model": "gpt-4.1-mini",
    }
    assert "secret" not in set(_keys(exported))
    assert "messages" not in set(_keys(exported))
    assert "authorization" not in set(_keys(exported))


def test_collected_evidence_surfaces_injection_flagged_sources_and_passages() -> None:
    flagged_source_id = uuid4()
    clean_source_id = uuid4()
    flagged_ev_id = uuid4()
    clean_ev_id = uuid4()
    when = datetime(2026, 12, 8, tzinfo=timezone.utc)

    flagged_source = SimpleNamespace(
        id=flagged_source_id,
        url="https://untrusted.example/article",
        title="Injected page",
        domain="untrusted.example",
        publisher="untrusted.example",
        retrieved_at=when,
        excerpt="Sanitized excerpt",
        fetch_status="ok",
        metadata_json={
            "injection_flagged": True,
            "injection_severity": "severe",
            "injection_flags": ["override_instruction"],
        },
    )
    clean_source = SimpleNamespace(
        id=clean_source_id,
        url="https://docs.example/guide",
        title="Clean docs",
        domain="docs.example",
        publisher="Docs",
        retrieved_at=when,
        excerpt="Clean excerpt",
        fetch_status="ok",
        metadata_json=None,
    )
    evidence = [
        SimpleNamespace(
            id=flagged_ev_id,
            task_id="research-1",
            source_id=flagged_source_id,
            claim="Claim A",
            passage="Passage A",
            evidence_type="quote",
            support_status="supported",
            confidence=0.7,
            created_at=when,
        ),
        SimpleNamespace(
            id=clean_ev_id,
            task_id="research-1",
            source_id=clean_source_id,
            claim="Claim B",
            passage="Passage B",
            evidence_type="quote",
            support_status="supported",
            confidence=0.9,
            created_at=when,
        ),
    ]

    collected = collected_evidence([], [flagged_source, clean_source], evidence, unresolved=[])
    sources_by_id = {row["id"]: row for row in collected["sources"]}
    ev_by_id = {row["id"]: row for row in collected["evidence"]}

    assert sources_by_id[str(flagged_source_id)]["injectionFlagged"] is True
    assert sources_by_id[str(flagged_source_id)]["injectionSeverity"] == "severe"
    assert "injectionFlagged" not in sources_by_id[str(clean_source_id)]

    assert ev_by_id[str(flagged_ev_id)]["injectionFlagged"] is True
    assert ev_by_id[str(flagged_ev_id)]["injectionSeverity"] == "severe"
    assert "injectionFlagged" not in ev_by_id[str(clean_ev_id)]
