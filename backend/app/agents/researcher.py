"""One research task: search, fetch, and store evidence. No other task is updated."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from app.agents.providers.demo import DemoProvider
from app.core.config import get_settings
from app.domain.budgets import BudgetExhausted, ErrorClass
from app.guardrails.content_guard import scan_untrusted_content
from app.guardrails.deterministic import normalize_prompt
from app.persistence.models import ResearchTask
from app.persistence.repositories import NewEvidence, NewSource, ResearchRepository
from app.tools.gateway import ToolError, ToolGateway

_PROMPT_PATH = Path(__file__).with_name("prompts") / "researcher.md"


def system_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


async def research_task(
    gateway: ToolGateway,
    repo: ResearchRepository,
    task: ResearchTask,
    *,
    run_id,
    attempt: int,
    expected_version: int | None = None,
    refresh: Callable[[], Awaitable[None]] | None = None,
    demo_mode: bool | None = None,
) -> dict[str, object]:
    """Search and fetch. Page text is stored; a snippet is stored only when fetch cannot."""

    system = system_prompt()
    stored = await repo.list_sources(run_id)
    if repo.session.in_transaction():
        await repo.session.commit()
    used = {source.canonical_url or source.url for source in stored}
    query = _query_for(task, used, demo_mode=demo_mode)
    if refresh is not None:
        await refresh()
    hits = await gateway.call(
        "web_search",
        {"query": query, "max_results": 1},
        run_id=run_id,
        task_id=task.id,
        attempt=attempt,
        expected_version=expected_version,
    )
    tool_results: list[dict[str, object]] = [{"tool": "web_search", "result": hits}]
    sources: list[NewSource] = []
    evidence: list[NewEvidence] = []
    extra_events: list[tuple[str, dict[str, object]]] = []
    snippet_only = False
    policy_blocked_count = 0
    for hit in hits:
        url = str(hit["url"])
        snippet = str(hit.get("snippet") or "")
        domain = str(hit.get("domain") or urlsplit(url).hostname or "")
        if refresh is not None:
            await refresh()
        try:
            page = await gateway.call(
                "fetch_page",
                {"url": url},
                run_id=run_id,
                task_id=task.id,
                attempt=attempt,
                expected_version=expected_version,
            )
        except ToolError as exc:
            if exc.error_class is not ErrorClass.PERMANENT:
                raise
            if exc.policy_blocked:
                policy_blocked_count += 1
                tool_results.append(
                    {"tool": "fetch_page", "url": url, "error": str(exc), "policy_blocked": True}
                )
                continue
            snippet_only = True
            snippet_scan = scan_untrusted_content(snippet)
            safe_snippet = snippet_scan.sanitized_text
            metadata = _injection_metadata(snippet_scan)
            if snippet_scan.flagged:
                extra_events.append(
                    (
                        "content.injection_flagged",
                        {
                            "url": url,
                            "domain": domain or "unknown",
                            "severity": snippet_scan.severity,
                            "flags": list(snippet_scan.flags),
                            "redacted_spans": snippet_scan.redacted_count,
                            "source_kind": "snippet",
                        },
                    )
                )
            sources.append(_snippet_source(hit, url, safe_snippet, metadata_json=metadata))
            evidence.append(_evidence(len(sources) - 1, task.question, safe_snippet, "snippet_only"))
            tool_results.append({"tool": "fetch_page", "url": url, "error": str(exc)})
            continue
        except BudgetExhausted:
            raise
        raw_text = str(page.get("text") or "")
        page_scan = scan_untrusted_content(raw_text)
        safe_text = page_scan.sanitized_text
        metadata = _injection_metadata(page_scan)
        if page_scan.flagged:
            extra_events.append(
                (
                    "content.injection_flagged",
                    {
                        "url": url,
                        "domain": domain or "unknown",
                        "severity": page_scan.severity,
                        "flags": list(page_scan.flags),
                        "redacted_spans": page_scan.redacted_count,
                        "source_kind": "page",
                    },
                )
            )
        content_hash = (
            _hash(safe_text)
            if page_scan.flagged
            else str(page.get("content_hash") or _hash(safe_text))
        )
        sources.append(
            NewSource(
                url=url,
                canonical_url=page.get("canonical_url") or None,
                title=str(page.get("title") or hit.get("title") or url),
                domain=domain,
                publisher=domain,
                content_hash=content_hash,
                excerpt=safe_text,
                fetch_status="ok",
                metadata_json=metadata,
            )
        )
        evidence.append(_evidence(len(sources) - 1, task.question, safe_text, "supported"))
        tool_results.append({"tool": "fetch_page", "url": url, "result": page})
    if policy_blocked_count and not sources:
        summary = f"Skipped {policy_blocked_count} URL(s) blocked by run domain policy."
    elif policy_blocked_count and sources:
        summary = (
            f"Stored passages from fetched pages ({policy_blocked_count} URL(s) blocked by domain policy)."
        )
    elif snippet_only:
        summary = "Fetch was blocked or failed permanently. Stored the snippet only."
    elif sources:
        summary = "Stored passages from fetched pages."
    else:
        summary = "Search returned no pages."
    output = {
        "summary": summary,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": task.question},
            {"role": "tool", "content": tool_results},
        ],
    }
    await repo.commit_task_success(
        run_id=run_id,
        task_id=task.id,
        output=output,
        sources=sources,
        evidence=evidence,
        expected_attempt=attempt,
        expected_version=expected_version,
        extra_events=extra_events,
    )
    return output


def _query_for(
    task: ResearchTask,
    used: set[str],
    *,
    demo_mode: bool | None = None,
) -> str:
    """Pick a demo query whose first hit is not already stored for this run."""

    cleaned = " ".join(normalize_prompt(task.question).split())
    base = cleaned[:500] or task.id
    simulated = get_settings().demo_mode if demo_mode is None else demo_mode
    if not simulated:
        return base
    provider = DemoProvider()
    for salt in range(30):
        query = f"{task.id} {salt} {base}"[:500]
        hits = provider.search(query, 1)
        if hits and hits[0].url not in used:
            return query
    return base


def _evidence(index: int, question: str, passage: str, support_status: str) -> NewEvidence:
    claim = question.strip()[:500] or "research claim"
    return NewEvidence(
        source_index=index,
        claim=claim,
        passage=passage,
        evidence_type="quote",
        support_status=support_status,
        confidence=Decimal("0.8"),
    )


def _injection_metadata(scan) -> dict[str, object] | None:
    if not scan.flagged:
        return None
    return {
        "injection_flagged": True,
        "injection_severity": scan.severity,
        "injection_flags": list(scan.flags),
        "redacted_spans": scan.redacted_count,
    }


def _snippet_source(
    hit: dict[str, Any],
    url: str,
    snippet: str,
    *,
    metadata_json: dict[str, object] | None = None,
) -> NewSource:
    domain = str(hit.get("domain") or urlsplit(url).hostname or "")
    return NewSource(
        url=url,
        title=str(hit.get("title") or url),
        domain=domain or "unknown",
        publisher=domain or "unknown",
        content_hash=_hash(snippet),
        excerpt=snippet,
        fetch_status="blocked",
        metadata_json=metadata_json,
    )


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
