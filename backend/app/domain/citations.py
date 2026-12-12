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


_CITATION = __import__("re").compile(r"\{\{([^{}]+)\}\}")


class ReportValidationError(ValueError):
    """A report citation does not match a persisted source."""


def validate_report(
    *,
    markdown: str,
    blocks: list[dict[str, object]],
    limitations: list[str],
    sources: list[object],
    evidence: list[object],
) -> None:
    """Reject unknown citation tokens and citations the evidence does not support."""

    tokens = _citation_tokens(markdown, limitations, blocks)
    known = {_source_id(source) for source in sources}
    unknown: list[str] = []
    for token in tokens:
        if token not in known and token not in unknown:
            unknown.append(token)
    if unknown:
        if len(unknown) == 1:
            raise ReportValidationError(f"unknown citation {unknown[0]}")
        raise ReportValidationError(f"unknown citations: {', '.join(unknown)}")
    limitations_text = " ".join(limitations).lower()
    unsupported: list[str] = []
    for token in tokens:
        rows = [item for item in evidence if _source_id(item, "source_id") == token]
        if not _evidence_allows(rows, limitations_text) and token not in unsupported:
            unsupported.append(token)
    if unsupported:
        if len(unsupported) == 1:
            raise ReportValidationError(f"citation {unsupported[0]} is not supported")
        raise ReportValidationError(f"citations not supported: {', '.join(unsupported)}")


def _citation_tokens(markdown: str, limitations: list[str], blocks: list[dict[str, object]]) -> list[str]:
    texts = [markdown, *limitations]
    for block in blocks:
        texts.append(_block_text(block))
    found: list[str] = []
    for text in texts:
        found.extend(_CITATION.findall(text))
    return found


def _block_text(block: dict[str, object]) -> str:
    parts: list[str] = []
    for key in ("text", "title", "body", "caption"):
        value = block.get(key)
        if isinstance(value, str):
            parts.append(value)
    items = block.get("items")
    if isinstance(items, list):
        parts.extend(str(item) for item in items)
    columns = block.get("columns")
    if isinstance(columns, list):
        parts.extend(str(col) for col in columns)
    rows = block.get("rows")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, list):
                parts.extend(str(cell) for cell in row)
    return "\n".join(parts)


def _source_id(item: object, field: str = "id") -> str:
    if isinstance(item, dict):
        return str(item[field])
    return str(getattr(item, field))


def _status(item: object) -> str:
    if isinstance(item, dict):
        return str(item.get("support_status", ""))
    return str(getattr(item, "support_status", ""))


def _evidence_allows(rows: list[object], limitations_text: str) -> bool:
    if not rows:
        return False
    statuses = {_status(row) for row in rows}
    if statuses <= {"supported"}:
        return True
    if "snippet_only" in statuses and "snippet_only" in limitations_text:
        return statuses <= {"supported", "snippet_only"}
    return False
