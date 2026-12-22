"""One research task: search, fetch, and store evidence. No other task is updated."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.agents.providers.demo import DemoProvider
from app.core.config import get_settings
from app.domain.budgets import BudgetExhausted, ErrorClass, retrieval_plan_for_task
from app.guardrails.content_guard import scan_untrusted_content
from app.guardrails.deterministic import normalize_prompt
from app.domain.schemas import seed_sources_from_config
from app.persistence.models import ResearchTask, Source
from app.persistence.repositories import (
    ExistingSourceEvidence,
    NewEvidence,
    NewSource,
    ResearchRepository,
)
from app.tools.gateway import ToolError, ToolGateway
from app.tools.seeds import seed_document_url

_PROMPT_PATH = Path(__file__).with_name("prompts") / "researcher.md"


def system_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def _normalize_url(url: str) -> str:
    raw = url.strip()
    if not raw:
        return ""
    parsed = urlsplit(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}{query}"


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
    remaining_tasks: int = 1,
    seed_used_urls: set[str] | None = None,
) -> dict[str, object]:
    """Search and fetch multiple deduplicated sources scaled to depth and remaining budget."""

    system = system_prompt()
    stored = await repo.list_sources(run_id)
    if repo.session.in_transaction():
        await repo.session.commit()

    used: set[str] = set()
    stored_by_url: dict[str, Source] = {}
    for source in stored:
        for candidate in (source.url, source.canonical_url):
            if candidate:
                used.add(candidate)
                norm = _normalize_url(candidate)
                if norm:
                    used.add(norm)
                    stored_by_url.setdefault(norm, source)
    if seed_used_urls:
        for candidate in seed_used_urls:
            used.add(candidate)
            norm = _normalize_url(candidate)
            if norm:
                used.add(norm)

    run = await repo.get_run(run_id)
    if repo.session.in_transaction():
        await repo.session.commit()
    seed_urls, seed_documents = seed_sources_from_config(dict(run.configuration))

    retrieval_plan = retrieval_plan_for_task(
        gateway.budget,
        remaining_tasks=remaining_tasks,
    )
    sources_mode = gateway.budget.config.sources
    query = _query_for(task, used, demo_mode=demo_mode, sources=sources_mode)
    if refresh is not None:
        await refresh()
    sources: list[NewSource] = []
    evidence: list[NewEvidence] = []
    existing_evidence: list[ExistingSourceEvidence] = []
    extra_events: list[tuple[str, dict[str, object]]] = []
    tool_results: list[dict[str, object]] = []
    snippet_only = False
    policy_blocked_count = 0

    await _ingest_seed_documents(
        seed_documents,
        task=task,
        used=used,
        stored_by_url=stored_by_url,
        sources=sources,
        evidence=evidence,
        existing_evidence=existing_evidence,
        extra_events=extra_events,
        tool_results=tool_results,
    )
    await _ingest_seed_urls(
        seed_urls,
        gateway=gateway,
        task=task,
        run_id=run_id,
        attempt=attempt,
        expected_version=expected_version,
        refresh=refresh,
        remaining_tasks=remaining_tasks,
        used=used,
        stored_by_url=stored_by_url,
        sources=sources,
        evidence=evidence,
        existing_evidence=existing_evidence,
        extra_events=extra_events,
        tool_results=tool_results,
    )

    hits: list[dict[str, Any]] = []
    if gateway.budget.remaining_tool_calls > 0 or not (sources or existing_evidence):
        hits = await gateway.call(
            "web_search",
            {
                "query": query,
                "max_results": retrieval_plan.search_max_results,
                "sources": sources_mode,
                "search_depth": retrieval_plan.search_depth,
            },
            run_id=run_id,
            task_id=task.id,
            attempt=attempt,
            expected_version=expected_version,
        )
        tool_results.append({"tool": "web_search", "result": hits})

    fresh_hits: list[dict[str, Any]] = []
    reusable_hits: list[Source] = []
    seen_in_task: set[str] = set()
    for hit in hits:
        raw_url = str(hit.get("url") or "").strip()
        if not raw_url:
            continue
        norm_url = _normalize_url(raw_url)
        if norm_url in seen_in_task:
            continue
        seen_in_task.add(norm_url)
        if raw_url in used or norm_url in used:
            existing = stored_by_url.get(norm_url)
            if existing is not None and existing.fetch_status in {"ok", "uploaded"}:
                reusable_hits.append(existing)
            continue
        fresh_hits.append(hit)

    fetched_count = 0
    for hit in fresh_hits:
        if fetched_count >= retrieval_plan.target_sources:
            break
        if gateway.budget.remaining_tool_calls <= 0:
            break
        url = str(hit["url"])
        norm_url = _normalize_url(url)
        if norm_url in used:
            continue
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
            used.add(url)
            used.add(norm_url)
            sources.append(_snippet_source(hit, url, safe_snippet, metadata_json=metadata))
            evidence.append(_evidence(len(sources) - 1, task.question, safe_snippet, "snippet_only"))
            tool_results.append({"tool": "fetch_page", "url": url, "error": str(exc)})
            fetched_count += 1
            continue
        except BudgetExhausted:
            if sources or existing_evidence:
                break
            raise

        raw_text = str(page.get("text") or "")
        canonical = str(page.get("canonical_url") or "").strip() or None
        norm_canonical = _normalize_url(canonical) if canonical else ""
        used.add(url)
        used.add(norm_url)
        if canonical:
            used.add(canonical)
        if norm_canonical:
            used.add(norm_canonical)

        existing_canonical = stored_by_url.get(norm_canonical) if norm_canonical else None
        if existing_canonical is not None and existing_canonical.fetch_status in {"ok", "uploaded"}:
            existing_evidence.append(
                _existing_evidence(
                    existing_canonical.id,
                    task.question,
                    existing_canonical.excerpt,
                    "supported",
                )
            )
            tool_results.append({"tool": "fetch_page", "url": url, "result": page})
            fetched_count += 1
            continue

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
                canonical_url=canonical,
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
        fetched_count += 1

    if not sources and not existing_evidence and reusable_hits and not policy_blocked_count:
        reused = reusable_hits[0]
        existing_evidence.append(
            _existing_evidence(reused.id, task.question, reused.excerpt, "supported")
        )

    grounded_sources = [
        item for item in sources if item.fetch_status in {"ok", "uploaded"}
    ]
    total_grounded = len(grounded_sources) + len(existing_evidence)
    if policy_blocked_count and not total_grounded:
        summary = f"Skipped {policy_blocked_count} URL(s) blocked by run domain policy."
    elif policy_blocked_count and total_grounded:
        summary = (
            f"Stored passages from {total_grounded} source(s) "
            f"({policy_blocked_count} URL(s) blocked by domain policy)."
        )
    elif snippet_only and not any(item.fetch_status == "ok" for item in sources):
        summary = "Fetch was blocked or failed permanently. Stored the snippet only."
    elif snippet_only:
        summary = (
            f"Stored passages from {total_grounded} source(s) "
            "(some fetches fell back to snippets)."
        )
    elif grounded_sources:
        seed_count = sum(
            1
            for item in grounded_sources
            if isinstance(item.metadata_json, dict) and item.metadata_json.get("seed_source") is True
        )
        if seed_count:
            summary = (
                f"Stored passages from {len(grounded_sources)} source(s), "
                f"including {seed_count} seed source(s)."
            )
        else:
            summary = f"Stored passages from {len(grounded_sources)} fetched page(s)."
    elif existing_evidence:
        summary = f"Grounded task on {len(existing_evidence)} previously retrieved run source(s)."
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
        existing_evidence=existing_evidence,
        expected_attempt=attempt,
        expected_version=expected_version,
        extra_events=extra_events,
    )
    return output


async def _ingest_seed_documents(
    documents: list[dict[str, object]],
    *,
    task: ResearchTask,
    used: set[str],
    stored_by_url: dict[str, Source],
    sources: list[NewSource],
    evidence: list[NewEvidence],
    existing_evidence: list[ExistingSourceEvidence],
    extra_events: list[tuple[str, dict[str, object]]],
    tool_results: list[dict[str, object]],
) -> None:
    for document in documents:
        doc_id = str(document.get("id") or "").strip()
        text = str(document.get("text") or "").strip()
        if not doc_id or not text:
            continue
        url = seed_document_url(doc_id)
        existing = stored_by_url.get(url)
        if existing is not None and existing.fetch_status in {"ok", "uploaded"}:
            existing_evidence.append(
                _existing_evidence(existing.id, task.question, existing.excerpt, "supported")
            )
            used.add(url)
            continue
        if url in used:
            continue
        scan = scan_untrusted_content(text)
        safe_text = scan.sanitized_text
        metadata: dict[str, object] = {
            "seed_source": True,
            "seed_kind": "document",
            "filename": str(document.get("filename") or ""),
            "media_type": str(document.get("mediaType") or document.get("media_type") or ""),
        }
        flagged = _injection_metadata(scan)
        if flagged:
            metadata.update(flagged)
            extra_events.append(
                (
                    "content.injection_flagged",
                    {
                        "url": url,
                        "domain": "uploaded",
                        "severity": scan.severity,
                        "flags": list(scan.flags),
                        "redacted_spans": scan.redacted_count,
                        "source_kind": "seed_document",
                    },
                )
            )
        title = str(document.get("title") or document.get("filename") or url)
        sources.append(
            NewSource(
                url=url,
                canonical_url=url,
                title=title,
                domain="uploaded",
                publisher=str(document.get("filename") or "uploaded"),
                content_hash=_hash(safe_text),
                excerpt=safe_text,
                fetch_status="uploaded",
                metadata_json=metadata,
            )
        )
        evidence.append(_evidence(len(sources) - 1, task.question, safe_text, "supported"))
        used.add(url)
        tool_results.append({"tool": "seed_document", "id": doc_id, "url": url})


async def _ingest_seed_urls(
    urls: list[str],
    *,
    gateway: ToolGateway,
    task: ResearchTask,
    run_id,
    attempt: int,
    expected_version: int | None,
    refresh: Callable[[], Awaitable[None]] | None,
    remaining_tasks: int,
    used: set[str],
    stored_by_url: dict[str, Source],
    sources: list[NewSource],
    evidence: list[NewEvidence],
    existing_evidence: list[ExistingSourceEvidence],
    extra_events: list[tuple[str, dict[str, object]]],
    tool_results: list[dict[str, object]],
) -> None:
    reserve = max(1, remaining_tasks)
    for url in urls:
        norm = _normalize_url(url)
        existing = stored_by_url.get(norm) or stored_by_url.get(url)
        if existing is not None:
            if existing.fetch_status in {"ok", "uploaded"}:
                existing_evidence.append(
                    _existing_evidence(existing.id, task.question, existing.excerpt, "supported")
                )
            used.add(url)
            used.add(norm)
            continue
        if url in used or norm in used:
            continue
        if gateway.budget.remaining_tool_calls <= reserve:
            break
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
            domain = urlsplit(url).hostname or "unknown"
            sources.append(
                NewSource(
                    url=url,
                    canonical_url=norm or url,
                    title=url,
                    domain=domain,
                    publisher=domain,
                    content_hash=_hash(""),
                    excerpt="",
                    fetch_status="blocked",
                    metadata_json={
                        "seed_source": True,
                        "seed_kind": "url",
                        "fetch_error": str(exc),
                    },
                )
            )
            used.add(url)
            used.add(norm)
            tool_results.append(
                {
                    "tool": "fetch_page",
                    "url": url,
                    "error": str(exc),
                    "seed": True,
                    "policy_blocked": exc.policy_blocked,
                }
            )
            continue
        except BudgetExhausted:
            break
        raw_text = str(page.get("text") or "")
        scan = scan_untrusted_content(raw_text)
        safe_text = scan.sanitized_text
        metadata: dict[str, object] = {"seed_source": True, "seed_kind": "url"}
        flagged = _injection_metadata(scan)
        if flagged:
            metadata.update(flagged)
            extra_events.append(
                (
                    "content.injection_flagged",
                    {
                        "url": url,
                        "domain": urlsplit(url).hostname or "unknown",
                        "severity": scan.severity,
                        "flags": list(scan.flags),
                        "redacted_spans": scan.redacted_count,
                        "source_kind": "seed_url",
                    },
                )
            )
        canonical = str(page.get("canonical_url") or "").strip() or url
        domain = urlsplit(url).hostname or "unknown"
        sources.append(
            NewSource(
                url=url,
                canonical_url=canonical,
                title=str(page.get("title") or url),
                domain=domain,
                publisher=domain,
                content_hash=str(page.get("content_hash") or _hash(safe_text)),
                excerpt=safe_text,
                fetch_status="ok",
                metadata_json=metadata,
            )
        )
        evidence.append(_evidence(len(sources) - 1, task.question, safe_text, "supported"))
        used.add(url)
        used.add(norm)
        used.add(canonical)
        tool_results.append({"tool": "fetch_page", "url": url, "result": page, "seed": True})


def _query_for(
    task: ResearchTask,
    used: set[str],
    *,
    demo_mode: bool | None = None,
    sources: str = "mixed",
) -> str:
    """Pick a demo query whose hits prioritize URLs not already stored for this run."""

    cleaned = " ".join(normalize_prompt(task.question).split())
    base = cleaned[:500] or task.id
    simulated = get_settings().demo_mode if demo_mode is None else demo_mode
    if not simulated:
        return base
    provider = DemoProvider()
    for salt in range(30):
        query = f"{task.id} {salt} {base}"[:500]
        hits = provider.search(query, 4, sources=sources)
        if hits and any(hit.url not in used and _normalize_url(hit.url) not in used for hit in hits):
            return query
    return base


def _evidence(
    index: int,
    question: str,
    passage: str,
    support_status: str,
    *,
    evidence_type: str = "quote",
) -> NewEvidence:
    claim = question.strip()[:500] or "research claim"
    return NewEvidence(
        source_index=index,
        claim=claim,
        passage=passage,
        evidence_type=evidence_type,
        support_status=support_status,
        confidence=Decimal("0.8"),
    )


def _existing_evidence(
    source_id,
    question: str,
    passage: str,
    support_status: str,
    *,
    evidence_type: str = "quote",
) -> ExistingSourceEvidence:
    claim = question.strip()[:500] or "research claim"
    return ExistingSourceEvidence(
        source_id=source_id,
        claim=claim,
        passage=passage,
        evidence_type=evidence_type,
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
