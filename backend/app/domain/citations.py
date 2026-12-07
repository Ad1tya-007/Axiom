"""Deterministic citation checks. They do not call a model."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CitationCheck:
    support_status: str
    issues: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return self.support_status == "supported" and not self.issues


def check_citation(
    *,
    passage: str,
    excerpt: str,
    evidence_url: str | None,
    source_url: str | None,
    source_in_run: bool,
    content_hash: str | None,
    retrieved_at: object | None,
) -> CitationCheck:
    """Record every failed check. A missing hash or timestamp is not a silent pass."""

    issues: list[str] = []
    if not source_in_run:
        issues.append("source does not belong to this run")
    passage_ok = _passage_supported(passage, excerpt)
    if not passage_ok:
        issues.append("passage is not supported by the excerpt")
    if (evidence_url or "") != (source_url or ""):
        issues.append("url does not match the source")
    if not content_hash:
        issues.append("content hash is missing")
    if retrieved_at is None or retrieved_at == "":
        issues.append("retrieved_at is missing")
    status = "supported" if passage_ok and not issues else "unsupported"
    return CitationCheck(support_status=status, issues=tuple(issues))


def _passage_supported(passage: str, excerpt: str) -> bool:
    if passage and passage in excerpt:
        return True
    tokens = _tokens(passage)
    if not tokens:
        return False
    excerpt_tokens = set(_tokens(excerpt))
    overlap = sum(1 for token in tokens if token in excerpt_tokens) / len(tokens)
    return overlap >= 0.5


def _tokens(text: str) -> list[str]:
    return [token for token in text.lower().split() if token]
