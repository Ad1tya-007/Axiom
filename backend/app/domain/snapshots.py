"""Deterministic evidence snapshot hashing for human approval binding."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class EvidenceSnapshot:
    digest: str
    source_ids: list[str]
    evidence_ids: list[str]


@dataclass(frozen=True)
class PlanSnapshot:
    digest: str
    task_ids: list[str]


def compute_plan_snapshot(tasks: Sequence[object]) -> PlanSnapshot:
    """Compute a canonical SHA-256 digest and sorted task ID list for a run's plan."""

    ordered = sorted(tasks, key=lambda task: str(getattr(task, "id")))
    task_ids = [str(getattr(task, "id")) for task in ordered]
    payload = {
        "tasks": [
            {
                "id": str(getattr(task, "id")),
                "task_type": str(getattr(task, "task_type", "") or ""),
                "title": str(getattr(task, "title", "") or ""),
                "question": str(getattr(task, "question", "") or ""),
                "dependencies": [str(dep) for dep in (getattr(task, "dependencies", None) or [])],
                "assigned_worker": str(
                    getattr(task, "assigned_worker", None)
                    or getattr(task, "assigned_role", "")
                    or ""
                ),
            }
            for task in ordered
        ]
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return PlanSnapshot(digest=digest, task_ids=task_ids)


def _critic_unresolved(critic: object | None) -> list[str]:
    if critic is None:
        return []
    output = getattr(critic, "output_json", None)
    if not isinstance(output, dict):
        return []
    raw = output.get("unresolved")
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw]


def compute_evidence_snapshot(
    sources: Sequence[object],
    evidence: Sequence[object],
    critic: object | None = None,
) -> EvidenceSnapshot:
    """Compute a canonical SHA-256 digest and sorted ID lists for a run's evidence."""

    ordered_sources = sorted(sources, key=lambda source: str(getattr(source, "id")))
    ordered_evidence = sorted(evidence, key=lambda item: str(getattr(item, "id")))

    source_ids = [str(getattr(source, "id")) for source in ordered_sources]
    evidence_ids = [str(getattr(item, "id")) for item in ordered_evidence]

    payload = {
        "sources": [
            {
                "id": str(getattr(source, "id")),
                "url": str(getattr(source, "url", "") or ""),
                "canonical_url": getattr(source, "canonical_url", None),
                "title": str(getattr(source, "title", "") or ""),
                "domain": str(getattr(source, "domain", "") or ""),
                "publisher": str(getattr(source, "publisher", "") or ""),
                "content_hash": str(getattr(source, "content_hash", "") or ""),
                "excerpt": str(getattr(source, "excerpt", "") or ""),
                "fetch_status": str(getattr(source, "fetch_status", "") or ""),
            }
            for source in ordered_sources
        ],
        "evidence": [
            {
                "id": str(getattr(item, "id")),
                "task_id": str(getattr(item, "task_id", "") or ""),
                "source_id": str(getattr(item, "source_id")),
                "claim": str(getattr(item, "claim", "") or ""),
                "passage": str(getattr(item, "passage", "") or ""),
                "evidence_type": str(getattr(item, "evidence_type", "") or ""),
                "support_status": str(getattr(item, "support_status", "") or ""),
            }
            for item in ordered_evidence
        ],
        "critic": {
            "version": getattr(critic, "version", None) if critic is not None else None,
            "unresolved": _critic_unresolved(critic),
        },
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return EvidenceSnapshot(
        digest=digest,
        source_ids=source_ids,
        evidence_ids=evidence_ids,
    )
