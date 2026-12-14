"""Unit tests for deterministic evidence snapshot hashing and approval payload exposure."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from app.domain.snapshots import compute_evidence_snapshot
from app.presenters.frontend import approval_payload


def _source(sid, *, excerpt: str = "WAL replay text", content_hash: str = "h1"):
    return SimpleNamespace(
        id=sid,
        url=f"https://example.org/{sid}",
        canonical_url=f"https://example.org/{sid}",
        title="Doc",
        domain="example.org",
        publisher="Example",
        content_hash=content_hash,
        excerpt=excerpt,
        fetch_status="ok",
    )


def _evidence(eid, sid, *, passage: str = "WAL replay text", support_status: str = "supported"):
    return SimpleNamespace(
        id=eid,
        task_id="research-1",
        source_id=sid,
        claim="How does WAL replay work?",
        passage=passage,
        evidence_type="quote",
        support_status=support_status,
    )


def test_snapshot_hash_is_order_independent_and_sensitive_to_mutations() -> None:
    s1, s2 = uuid4(), uuid4()
    e1, e2 = uuid4(), uuid4()
    critic = SimpleNamespace(version=2, output_json={"unresolved": ["gap-a"]})

    first = compute_evidence_snapshot(
        [_source(s1), _source(s2)],
        [_evidence(e1, s1), _evidence(e2, s2)],
        critic,
    )
    reordered = compute_evidence_snapshot(
        [_source(s2), _source(s1)],
        [_evidence(e2, s2), _evidence(e1, s1)],
        critic,
    )
    assert first == reordered
    assert len(first.digest) == 64
    assert first.source_ids == sorted([str(s1), str(s2)])
    assert first.evidence_ids == sorted([str(e1), str(e2)])

    mutated_passage = compute_evidence_snapshot(
        [_source(s1), _source(s2)],
        [_evidence(e1, s1, passage="changed text"), _evidence(e2, s2)],
        critic,
    )
    assert mutated_passage.digest != first.digest

    mutated_hash = compute_evidence_snapshot(
        [_source(s1, content_hash="h2"), _source(s2)],
        [_evidence(e1, s1), _evidence(e2, s2)],
        critic,
    )
    assert mutated_hash.digest != first.digest

    mutated_support = compute_evidence_snapshot(
        [_source(s1), _source(s2)],
        [_evidence(e1, s1, support_status="unsupported"), _evidence(e2, s2)],
        critic,
    )
    assert mutated_support.digest != first.digest

    mutated_critic = compute_evidence_snapshot(
        [_source(s1), _source(s2)],
        [_evidence(e1, s1), _evidence(e2, s2)],
        SimpleNamespace(version=3, output_json={"unresolved": ["gap-a"]}),
    )
    assert mutated_critic.digest != first.digest


def test_approval_payload_exposes_snapshot_hash_when_present() -> None:
    bound = SimpleNamespace(
        status="pending",
        reviewer_instruction="",
        evidence_snapshot_hash="a" * 64,
    )
    payload = approval_payload(bound, [])
    assert payload["snapshotHash"] == "a" * 64

    legacy = SimpleNamespace(status="pending", reviewer_instruction="")
    assert "snapshotHash" not in approval_payload(legacy, [])
