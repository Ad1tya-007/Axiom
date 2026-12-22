"""Follow-up investigation context seeding and prompt formatting.

Extracts a bounded, secret-free summary of a completed parent run's report,
unresolved critic gaps, limitations, and optionally vetted parent sources so
child follow-up runs build directly on prior findings without risking invalid
cross-run citations.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from app.core.logging import sanitize_url, scrub_secrets
from app.core.security import is_domain_allowed
from app.persistence.models import Approval, Evidence, Report, ResearchRun, ResearchTask, Source

_CITE_TOKEN = re.compile(r"\{\{[^{}]+\}\}")
_PLACEHOLDER_CONFLICTS = frozenset(
    {
        "no unresolved disagreements were identified across the stored sources.",
        "no unresolved issues.",
        "none.",
    }
)
_PLACEHOLDER_LIMITS = frozenset(
    {
        "no additional limitations were recorded.",
        "none.",
    }
)

_MAX_SUMMARY_CHARS = 1200
_MAX_TITLE_CHARS = 200
_MAX_ITEM_CHARS = 300
_MAX_ITEMS = 10
_MAX_VETTED_SOURCES = 12
_MAX_EXCERPT_CHARS = 320


def strip_citation_tokens(text: str) -> str:
    """Remove {{source-id}} markers and normalize whitespace for cross-run context."""

    cleaned = _CITE_TOKEN.sub("", text)
    return " ".join(cleaned.split()).strip()


def _clean_text(value: object, *, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    stripped = strip_citation_tokens(scrub_secrets(value))
    if len(stripped) <= limit:
        return stripped
    return stripped[: max(1, limit - 1)].rstrip() + "…"


def _dedupe_bounded(values: Sequence[str], *, limit: int = _MAX_ITEMS) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        cleaned = _clean_text(raw, limit=_MAX_ITEM_CHARS)
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def _critic_task(tasks: Sequence[ResearchTask]) -> ResearchTask | None:
    named = next((task for task in tasks if task.id == "critic"), None)
    if named is not None:
        return named
    return next((task for task in tasks if task.task_type == "critic"), None)


def _extract_unresolved_issues(
    critic: ResearchTask | None,
    evidence: Sequence[Evidence],
    structured_sections: Mapping[str, object],
) -> list[str]:
    raw_issues: list[str] = []
    if critic is not None and isinstance(critic.output_json, dict):
        unresolved = critic.output_json.get("unresolved")
        if isinstance(unresolved, list):
            for item in unresolved:
                if isinstance(item, str) and item.strip():
                    raw_issues.append(item)

        judgments = critic.output_json.get("judgments")
        if isinstance(judgments, list):
            evidence_by_id = {str(item.id): item for item in evidence}
            for entry in judgments:
                if not isinstance(entry, dict):
                    continue
                semantic = entry.get("semantic_support")
                if semantic not in {"contradicts", "unclear"}:
                    continue
                ev_id = str(entry.get("evidence_id") or "")
                ev = evidence_by_id.get(ev_id)
                if ev is not None and ev.claim.strip():
                    raw_issues.append(f"Critic marked claim as {semantic}: {ev.claim.strip()}")

    blocks = structured_sections.get("blocks")
    if isinstance(blocks, list):
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "callout" and block.get("tone") == "conflict":
                body = _clean_text(block.get("body") or block.get("text") or "", limit=_MAX_ITEM_CHARS)
                if body and body.casefold() not in _PLACEHOLDER_CONFLICTS:
                    raw_issues.append(body)

    return _dedupe_bounded(raw_issues)


def _extract_limitations(structured_sections: Mapping[str, object]) -> list[str]:
    raw_limits: list[str] = []
    stored = structured_sections.get("limitations")
    if isinstance(stored, list):
        for item in stored:
            if isinstance(item, str):
                cleaned = _clean_text(item, limit=_MAX_ITEM_CHARS)
                if cleaned and cleaned.casefold() not in _PLACEHOLDER_LIMITS:
                    raw_limits.append(cleaned)

    blocks = structured_sections.get("blocks")
    if isinstance(blocks, list):
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "callout" and block.get("tone") == "limitation":
                body = _clean_text(block.get("body") or block.get("text") or "", limit=_MAX_ITEM_CHARS)
                if body and body.casefold() not in _PLACEHOLDER_LIMITS:
                    raw_limits.append(body)

    return _dedupe_bounded(raw_limits)


def _select_vetted_sources(
    sources: Sequence[Source],
    evidence: Sequence[Evidence],
    *,
    approved: Approval | None,
    allowed_domains: Sequence[str] = (),
    blocked_domains: Sequence[str] = (),
) -> list[dict[str, str]]:
    pinned_source_ids = (
        {str(sid) for sid in approved.snapshot_source_ids}
        if approved is not None and approved.snapshot_source_ids is not None
        else None
    )
    pinned_evidence_ids = (
        {str(eid) for eid in approved.snapshot_evidence_ids}
        if approved is not None and approved.snapshot_evidence_ids is not None
        else None
    )

    evidence_by_source: dict[str, list[Evidence]] = {}
    for item in evidence:
        if pinned_evidence_ids is not None and str(item.id) not in pinned_evidence_ids:
            continue
        evidence_by_source.setdefault(str(item.source_id), []).append(item)

    ordered = sorted(sources, key=lambda src: (src.retrieved_at, str(src.id)))
    selected: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for source in ordered:
        sid = str(source.id)
        if pinned_source_ids is not None and sid not in pinned_source_ids:
            continue
        rows = evidence_by_source.get(sid, [])
        if rows:
            statuses = {row.support_status for row in rows}
            if "unsupported" in statuses:
                continue
            if not (statuses & {"supported", "snippet_only"}):
                continue
        elif source.fetch_status != "ok":
            continue

        safe_url = sanitize_url(source.url)
        if not safe_url:
            continue
        if allowed_domains or blocked_domains:
            if not is_domain_allowed(
                safe_url,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
            ):
                continue

        dedupe_key = (source.canonical_url or safe_url).strip().lower()
        if dedupe_key in seen_urls:
            continue
        seen_urls.add(dedupe_key)

        selected.append(
            {
                "sourceId": sid,
                "title": _clean_text(source.title, limit=200) or safe_url,
                "domain": scrub_secrets(source.domain),
                "url": safe_url,
                "publisher": _clean_text(source.publisher, limit=120) or scrub_secrets(source.domain),
                "excerpt": _clean_text(source.excerpt, limit=_MAX_EXCERPT_CHARS),
            }
        )
        if len(selected) >= _MAX_VETTED_SOURCES:
            break

    return selected


def build_follow_up_context(
    parent_run: ResearchRun,
    parent_report: Report,
    *,
    tasks: Sequence[ResearchTask],
    sources: Sequence[Source],
    evidence: Sequence[Evidence],
    approved: Approval | None = None,
    include_parent_sources: bool = False,
    allowed_domains: Sequence[str] = (),
    blocked_domains: Sequence[str] = (),
) -> dict[str, object]:
    """Build the secret-free follow-up context payload stored on the child run."""

    sections = (
        parent_report.structured_sections
        if isinstance(parent_report.structured_sections, dict)
        else {}
    )
    critic = _critic_task(tasks)
    parent_title = _clean_text(sections.get("title") or parent_run.question, limit=_MAX_TITLE_CHARS)
    parent_summary = _clean_text(sections.get("summary") or "", limit=_MAX_SUMMARY_CHARS)
    unresolved = _extract_unresolved_issues(critic, evidence, sections)
    limitations = _extract_limitations(sections)
    vetted_sources = (
        _select_vetted_sources(
            sources,
            evidence,
            approved=approved,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )
        if include_parent_sources
        else []
    )
    return {
        "parentRunId": str(parent_run.id),
        "parentQuestion": _clean_text(parent_run.question, limit=600),
        "parentReportTitle": parent_title,
        "parentSummary": parent_summary,
        "unresolvedIssues": unresolved,
        "limitations": limitations,
        "includeParentSources": bool(include_parent_sources),
        "vettedSources": vetted_sources,
    }


def extract_follow_up_context(configuration: object) -> dict[str, object] | None:
    """Read and validate followUpContext from a run's stored configuration."""

    if not isinstance(configuration, Mapping):
        return None
    raw = configuration.get("followUpContext")
    if not isinstance(raw, Mapping):
        return None
    parent_run_id = raw.get("parentRunId")
    if not isinstance(parent_run_id, str) or not parent_run_id.strip():
        return None
    vetted_raw = raw.get("vettedSources")
    vetted: list[dict[str, str]] = []
    if isinstance(vetted_raw, list):
        for item in vetted_raw[:_MAX_VETTED_SOURCES]:
            if not isinstance(item, Mapping):
                continue
            url = sanitize_url(str(item.get("url") or ""))
            if not url:
                continue
            vetted.append(
                {
                    "sourceId": str(item.get("sourceId") or ""),
                    "title": _clean_text(item.get("title") or url, limit=200),
                    "domain": scrub_secrets(str(item.get("domain") or "")),
                    "url": url,
                    "publisher": _clean_text(item.get("publisher") or "", limit=120),
                    "excerpt": _clean_text(item.get("excerpt") or "", limit=_MAX_EXCERPT_CHARS),
                }
            )
    return {
        "parentRunId": parent_run_id.strip(),
        "parentQuestion": _clean_text(raw.get("parentQuestion") or "", limit=600),
        "parentReportTitle": _clean_text(raw.get("parentReportTitle") or "", limit=_MAX_TITLE_CHARS),
        "parentSummary": _clean_text(raw.get("parentSummary") or "", limit=_MAX_SUMMARY_CHARS),
        "unresolvedIssues": _dedupe_bounded(
            [str(item) for item in raw.get("unresolvedIssues", []) if isinstance(item, str)]
            if isinstance(raw.get("unresolvedIssues"), list)
            else []
        ),
        "limitations": _dedupe_bounded(
            [str(item) for item in raw.get("limitations", []) if isinstance(item, str)]
            if isinstance(raw.get("limitations"), list)
            else []
        ),
        "includeParentSources": bool(raw.get("includeParentSources")),
        "vettedSources": vetted,
    }


def parent_source_urls(configuration: object) -> set[str]:
    """Return URLs of vetted parent sources seeded into this follow-up run."""

    context = extract_follow_up_context(configuration)
    if context is None or not context.get("includeParentSources"):
        return set()
    urls: set[str] = set()
    for item in context.get("vettedSources", []):
        if isinstance(item, Mapping):
            url = str(item.get("url") or "").strip()
            if url:
                urls.add(url)
    return urls


def format_follow_up_context_for_prompt(context: Mapping[str, object]) -> str:
    """Format follow-up context as concise passive text for nonced prompt wrapping."""

    lines: list[str] = []
    parent_question = str(context.get("parentQuestion") or "").strip()
    parent_title = str(context.get("parentReportTitle") or "").strip()
    parent_summary = str(context.get("parentSummary") or "").strip()
    if parent_question:
        lines.append(f"Parent question: {parent_question}")
    if parent_title and parent_title != parent_question:
        lines.append(f"Parent report title: {parent_title}")
    if parent_summary:
        lines.append(f"Parent report summary: {parent_summary}")

    unresolved = context.get("unresolvedIssues")
    if isinstance(unresolved, list) and unresolved:
        lines.append("Unresolved critic gaps and disagreements:")
        for item in unresolved:
            text = str(item).strip()
            if text:
                lines.append(f"- {text}")

    limitations = context.get("limitations")
    if isinstance(limitations, list) and limitations:
        lines.append("Prior report limitations:")
        for item in limitations:
            text = str(item).strip()
            if text:
                lines.append(f"- {text}")

    vetted = context.get("vettedSources")
    if context.get("includeParentSources") and isinstance(vetted, list) and vetted:
        lines.append("Vetted parent sources (prior context only; do not invent citation tokens from these):")
        for src in vetted:
            if not isinstance(src, Mapping):
                continue
            title = str(src.get("title") or "").strip()
            domain = str(src.get("domain") or "").strip()
            url = str(src.get("url") or "").strip()
            excerpt = str(src.get("excerpt") or "").strip()
            header = " — ".join(part for part in (title, domain, url) if part)
            if excerpt:
                lines.append(f"- {header}: {excerpt}")
            elif header:
                lines.append(f"- {header}")

    return "\n".join(lines).strip()
