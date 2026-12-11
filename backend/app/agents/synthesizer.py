"""Write the report from accepted evidence. The question thread and tool logs stay out."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.providers import get_provider
from app.agents.providers.live_llm import ProviderCallError, UnsupportedProvider
from app.domain.citations import ReportValidationError, validate_report
from app.domain.state_machine import RunStatus
from app.evaluation.cost import capture_usage
from app.evaluation.runner import is_simulated_run
from app.observability.tracing import span
from app.persistence.models import Evidence, Source
from app.persistence.repositories import ResearchRepository

_PROMPT_PATH = Path(__file__).with_name("prompts") / "synthesizer.md"
_OUTLINE = [
    {"id": "summary", "label": "Executive summary"},
    {"id": "findings", "label": "Findings"},
    {"id": "evidence", "label": "Evidence"},
    {"id": "conflict", "label": "Disagreements and uncertainties"},
    {"id": "limits", "label": "Limitations"},
    {"id": "sources", "label": "Sources"},
]
_OUTLINE_IDS = tuple(item["id"] for item in _OUTLINE)
_OUTLINE_LABELS = {item["id"]: item["label"] for item in _OUTLINE}
_BLOCK_TYPES = {"paragraph", "heading", "list", "callout", "table"}
_SECRET = re.compile(r"(?i)(?:bearer\s+\S+|sk-[A-Za-z0-9_\-]+)")
_AUTH_HEADER = re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*)([^,\s}'\"]+)")
_PROVIDER_ERRORS = (
    ProviderCallError,
    UnsupportedProvider,
    httpx.HTTPError,
    TimeoutError,
    ConnectionError,
)
_CITE = re.compile(r"\{\{([^{}]+)\}\}")
_META_KEYS = {
    "title",
    "summary",
    "markdown",
    "report_markdown",
    "blocks",
    "sections",
    "limitations",
    "content",
    "text",
    "body",
    "report",
    "type",
    "id",
    "tone",
}
_SECTION_ALIASES = {
    "summary": "summary",
    "executive summary": "summary",
    "overview": "summary",
    "abstract": "summary",
    "findings": "findings",
    "key findings": "findings",
    "main findings": "findings",
    "key contributions": "findings",
    "results": "findings",
    "analysis": "findings",
    "synthesis": "findings",
    "evidence": "evidence",
    "supporting evidence": "evidence",
    "mechanisms": "evidence",
    "underlying mechanisms": "evidence",
    "empirical evidence": "evidence",
    "comparison": "evidence",
    "conflict": "conflict",
    "disagreements": "conflict",
    "uncertainties": "conflict",
    "disagreements and uncertainties": "conflict",
    "contradictory findings": "conflict",
    "contradictions": "conflict",
    "trade offs": "conflict",
    "open questions": "conflict",
    "open research problems": "conflict",
    "limits": "limits",
    "limitations": "limits",
    "limitations section": "limits",
    "caveats": "limits",
    "methodology": "limits",
    "scope and limitations": "limits",
    "sources": "sources",
    "references": "sources",
    "bibliography": "sources",
    "citations": "sources",
}
_PLACEHOLDER_LINES = {
    "No supported source was stored.",
    "No supported evidence passages were stored.",
    "No citable sources were stored.",
    "No unresolved disagreements were identified across the stored sources.",
    "No additional limitations were recorded.",
    "This run was simulated.",
}


@dataclass(frozen=True)
class Draft:
    title: str
    summary: str
    markdown: str
    blocks: list[dict[str, object]]
    limitations: list[str]


class ReportBlockModel(BaseModel):
    """One block the live model is asked to emit. Extra keys are kept."""

    model_config = ConfigDict(extra="allow")

    type: str = "paragraph"
    id: str | None = None
    text: str = ""
    content: str = ""
    title: str = ""
    body: str = ""
    tone: str | None = None
    items: list[str] = Field(default_factory=list)
    paragraphs: list[str] = Field(default_factory=list)


class ReportSectionModel(BaseModel):
    """One section aligned with the 6-item report outline."""

    model_config = ConfigDict(extra="allow")

    id: str = ""
    heading: str = ""
    content: str = ""
    text: str = ""
    paragraphs: list[str] = Field(default_factory=list)
    items: list[str] = Field(default_factory=list)
    blocks: list[ReportBlockModel] = Field(default_factory=list)


class ReportSchema(BaseModel):
    """JSON shape sent to the live model. Extra keys are kept for normalization."""

    model_config = ConfigDict(extra="allow")

    title: str = ""
    summary: str = ""
    sections: list[ReportSectionModel] | dict[str, object] | None = None
    blocks: list[object] | dict[str, object] | None = None
    limitations: list[object] | str | None = None
    markdown: str = ""
    content: str = ""
    text: str = ""
    body: str | list[object] | dict[str, object] | None = None


def system_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def compose_draft(
    provider: object,
    *,
    evidence: list[object],
    sources: list[object],
    issues: list[str],
    simulated: bool,
    question: str = "",
) -> Draft:
    """Ask the provider at most twice. The second call includes validation errors."""

    citable = _citable_sources(sources, evidence)
    error: str | None = None
    last: ReportValidationError | ProviderCallError | None = None
    for _ in range(2):
        try:
            raw = provider.complete_structured(
                ReportSchema,
                _messages(
                    evidence,
                    issues,
                    error,
                    question=question,
                    sources=sources,
                    simulated=simulated,
                ),
            )
            draft = _as_draft(
                raw,
                question=question,
                evidence=evidence,
                sources=sources,
                issues=issues,
                simulated=simulated,
                require_model_citation=bool(citable),
            )
            validate_report(
                markdown=draft.markdown,
                blocks=draft.blocks,
                limitations=draft.limitations,
                sources=sources,
                evidence=evidence,
            )
        except ReportValidationError as exc:
            error = _safe_report_error(exc)
            last = ReportValidationError(error)
            continue
        except UnsupportedProvider:
            raise
        except _PROVIDER_ERRORS as exc:
            last = ProviderCallError(_safe_provider_error(exc))
            continue
        except Exception as exc:
            error = _safe_report_error(exc)
            last = ReportValidationError(error)
            continue
        return draft
    assert last is not None
    raise last


async def synthesize_pending(session: AsyncSession) -> bool:
    """Write the report for one run that a person has approved."""

    repo = ResearchRepository(session)
    runs = await repo.list_by_status(RunStatus.SYNTHESIZING.value)
    if session.in_transaction():
        await session.commit()
    for run in runs:
        await write_report(session, run.id)
        return True
    return False


async def write_report(session: AsyncSession, run_id, *, provider: object | None = None) -> bool:
    repo = ResearchRepository(session)
    run = await repo.get_run(run_id)
    if run.status != RunStatus.SYNTHESIZING.value:
        return False
    version = run.version
    question = run.question
    run_model = _run_model(run)
    evidence = await repo.list_evidence(run_id)
    sources = await repo.list_sources(run_id)
    critic = await repo.get_task(run_id, "critic")
    issues = _issues(critic.output_json if critic is not None else None)
    if session.in_transaction():
        await session.commit()
    simulated = is_simulated_run(dict(run.configuration))
    usage = None
    try:
        if provider is None and simulated:
            draft = demo_report(question, evidence, sources, issues, simulated=True)
            with span("report.validate", run_id=str(run_id)):
                validate_report(
                    markdown=draft.markdown,
                    blocks=draft.blocks,
                    limitations=draft.limitations,
                    sources=sources,
                    evidence=evidence,
                )
        else:
            selected = provider if provider is not None else (
                get_provider(model=run_model) if run_model else get_provider()
            )
            with capture_usage() as usage:
                draft = compose_draft(
                    selected,
                    evidence=evidence,
                    sources=sources,
                    issues=issues,
                    simulated=simulated,
                    question=question,
                )
    except ReportValidationError as exc:
        if usage is not None and usage.total_tokens > 0:
            await repo.add_usage(run_id, tokens=usage.total_tokens, cost_estimate=usage.cost_usd)
        await repo.fail_run(
            run_id,
            RunStatus.SYNTHESIZING,
            version,
            f"citation validation failed: {exc}",
        )
        return False
    except _PROVIDER_ERRORS as exc:
        if usage is not None and usage.total_tokens > 0:
            await repo.add_usage(run_id, tokens=usage.total_tokens, cost_estimate=usage.cost_usd)
        await repo.fail_run(
            run_id,
            RunStatus.SYNTHESIZING,
            version,
            f"synthesis failed: {_safe_provider_error(exc)}",
        )
        return False
    if usage is not None and usage.total_tokens > 0:
        await repo.add_usage(run_id, tokens=usage.total_tokens, cost_estimate=usage.cost_usd)
    await repo.complete_with_report(
        run_id,
        version,
        markdown=draft.markdown,
        sections={
            "title": draft.title,
            "summary": draft.summary,
            "outline": _OUTLINE,
            "blocks": draft.blocks,
            "limitations": draft.limitations,
            "citationCoverage": _coverage(draft),
        },
        citation_map={str(source.id): source.url for source in sources},
    )
    return True


def demo_report(
    question: str,
    evidence: list[Evidence],
    sources: list[Source],
    issues: list[str],
    *,
    simulated: bool,
) -> Draft:
    by_source: dict[str, list[Evidence]] = {}
    for item in evidence:
        by_source.setdefault(str(item.source_id), []).append(item)
    limitations = ["This run was simulated."] if simulated else []
    citable: list[Source] = []
    snippet_note_added = False
    for source in sources:
        rows = by_source.get(str(source.id), [])
        statuses = {row.support_status for row in rows}
        if not rows or "unsupported" in statuses:
            continue
        if "snippet_only" in statuses and not snippet_note_added:
            limitations.append("Some passages are snippet_only because the page fetch did not succeed.")
            snippet_note_added = True
        citable.append(source)
    title = question.strip()[:120] or "Research findings"
    if not citable:
        summary = "No supported source was stored."
        findings_blocks: list[dict[str, object]] = [
            {"type": "paragraph", "text": "No supported source was stored."}
        ]
        evidence_blocks: list[dict[str, object]] = [
            {"type": "paragraph", "text": "No supported evidence passages were stored."}
        ]
        sources_blocks: list[dict[str, object]] = [
            {"type": "paragraph", "text": "No citable sources were stored."}
        ]
    else:
        first = citable[0]
        mark = _cite(str(first.id))
        summary = f"The stored sources support the findings. {mark}"
        findings_blocks = [
            {
                "type": "callout",
                "tone": "findings",
                "title": "Key takeaway",
                "body": f"Accepted passages agree on the recorded claim. {mark}",
            }
        ]
        evidence_blocks = [
            {
                "type": "paragraph",
                "text": f"{by_source[str(source.id)][0].passage} {_cite(str(source.id))}",
            }
            for source in citable
        ]
        sources_blocks = [
            {
                "type": "list",
                "items": [f"{source.title} {_cite(str(source.id))}" for source in citable],
            }
        ]
    conflict = (
        "; ".join(issues)
        if issues
        else "No unresolved disagreements were identified across the stored sources."
    )
    limits_body = " ".join(limitations) or "No additional limitations were recorded."
    blocks: list[dict[str, object]] = [
        {"type": "heading", "id": "summary", "text": _OUTLINE_LABELS["summary"]},
        {"type": "paragraph", "text": summary},
        {"type": "heading", "id": "findings", "text": _OUTLINE_LABELS["findings"]},
        *findings_blocks,
        {"type": "heading", "id": "evidence", "text": _OUTLINE_LABELS["evidence"]},
        *evidence_blocks,
        {"type": "heading", "id": "conflict", "text": _OUTLINE_LABELS["conflict"]},
        {
            "type": "callout",
            "tone": "conflict",
            "title": "Critic review",
            "body": conflict,
        },
        {"type": "heading", "id": "limits", "text": _OUTLINE_LABELS["limits"]},
        {
            "type": "callout",
            "tone": "limitation",
            "title": "Run caveats",
            "body": limits_body,
        },
        {"type": "heading", "id": "sources", "text": _OUTLINE_LABELS["sources"]},
        *sources_blocks,
    ]
    for block in blocks:
        if block["type"] not in _BLOCK_TYPES:
            raise ReportValidationError("unsupported block")
    markdown = _markdown(title, blocks)
    return Draft(title=title, summary=summary, markdown=markdown, blocks=blocks, limitations=limitations)


def _cite(source_id: str) -> str:
    return "{{" + source_id + "}}"


def _markdown(title: str, blocks: list[dict[str, object]]) -> str:
    """Render canonical Markdown directly from report blocks for exact site/file parity."""

    lines = [f"# {title}", ""]
    last_heading = ""
    for block in blocks:
        kind = block["type"]
        if kind == "heading":
            text = str(block.get("text") or "").strip()
            if not text:
                continue
            prefix = "###" if block.get("level") == 3 else "##"
            lines.extend([f"{prefix} {text}", ""])
            last_heading = text
        elif kind == "paragraph":
            text = str(block.get("text") or "").strip()
            if text:
                lines.extend([text, ""])
        elif kind == "callout":
            callout_title = str(block.get("title") or "").strip()
            body = str(block.get("body") or block.get("text") or "").strip()
            if not body:
                continue
            if callout_title and callout_title.lower() != last_heading.lower():
                lines.extend([f"### {callout_title}", "", body, ""])
            else:
                lines.extend([body, ""])
        elif kind == "list":
            items = [str(item).strip() for item in block.get("items", []) if str(item).strip()]
            if items:
                lines.extend([f"- {item}" for item in items])
                lines.append("")
        elif kind == "table":
            caption = str(block.get("caption") or "").strip()
            columns = [str(col).strip() for col in block.get("columns", [])]
            rows = block.get("rows", [])
            if caption:
                lines.extend([f"*{caption}*", ""])
            if columns:
                lines.append("| " + " | ".join(columns) + " |")
                lines.append("| " + " | ".join("---" for _ in columns) + " |")
                for row in rows:
                    if isinstance(row, list):
                        cells = [str(cell).replace("\n", " ").strip() for cell in row]
                        lines.append("| " + " | ".join(cells) + " |")
                lines.append("")
    return "\n".join(lines).strip() + "\n"


def _messages(
    evidence: list[object],
    issues: list[str],
    error: str | None,
    *,
    question: str = "",
    sources: list[object] | None = None,
    simulated: bool = False,
) -> list[dict[str, str]]:
    citable_sources = _citable_sources(sources or [], evidence)
    citable_ids = {_attr(source, "id") for source in citable_sources}
    source_lines: list[str] = []
    for source in citable_sources:
        sid = _attr(source, "id")
        title = _attr(source, "title")
        domain = _attr(source, "domain") or _attr(source, "publisher")
        url = _attr(source, "url")
        parts = [p for p in (title, domain, url) if p]
        desc = " — ".join(parts) if parts else sid
        source_lines.append(f"- {sid}: {desc}")
    passages: list[str] = []
    for item in evidence:
        status = _attr(item, "support_status")
        if status == "unsupported":
            continue
        source_id = _attr(item, "source_id")
        if citable_ids and source_id not in citable_ids:
            continue
        passage = _attr(item, "passage")
        claim = _attr(item, "claim")
        tag = f" [{status}]" if status == "snippet_only" else ""
        prefix = f"Claim: {claim} | " if claim else ""
        passages.append(f"- {prefix}{passage} (source {source_id}){tag}")
    outline = "\n".join(f"{index}. {item['id']} — {item['label']}" for index, item in enumerate(_OUTLINE, 1))
    sections = []
    if question.strip():
        sections.extend(["Research question:", question.strip()])
    if source_lines:
        sections.extend(["Stored sources (cite using {{sourceId}}):", "\n".join(source_lines)])
    sections.extend(
        [
            "Accepted evidence:",
            "\n".join(passages) or "None.",
            "Unresolved issues:",
            "\n".join(issues) or "None.",
            "Required 6-section outline:",
            outline,
        ]
    )
    if simulated:
        sections.append("Demo mode is enabled: state in limitations that this run was simulated.")
    if error:
        sections.extend(["Validation errors:", error])
    return [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": "\n".join(sections)},
    ]


def _as_draft(
    raw: object,
    *,
    question: str = "",
    evidence: list[object] | None = None,
    sources: list[object] | None = None,
    issues: list[str] | None = None,
    simulated: bool = False,
    require_model_citation: bool = False,
) -> Draft:
    if isinstance(raw, Draft):
        return raw
    payload = _report_payload(raw)
    title = str(payload.get("title") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    limitations = _limitations(payload.get("limitations"))
    supplied = _supplied_markdown(payload)
    blocks = _all_blocks(payload, supplied_markdown=supplied, title=title)
    if not _has_prose(blocks):
        raise ReportValidationError("report is missing the body")
    if require_model_citation:
        model_tokens = set(_CITE.findall(_plain(blocks)))
        if summary:
            model_tokens.update(_CITE.findall(summary))
        if not model_tokens:
            raise ReportValidationError(
                "report must cite at least one stored source using {{sourceId}} "
                "and cover all 6 outline sections"
            )
    if not title:
        title = question.strip()[:120] or "Research findings"
    canonical_blocks, canonical_summary, canonical_limitations = _canonicalize(
        blocks=blocks,
        summary=summary,
        limitations=limitations,
        evidence=evidence or [],
        sources=sources or [],
        issues=issues or [],
        simulated=simulated,
    )
    markdown = _markdown(title, canonical_blocks)
    return Draft(
        title=title,
        summary=canonical_summary or title,
        markdown=markdown,
        blocks=canonical_blocks,
        limitations=canonical_limitations,
    )


def _canonicalize(
    *,
    blocks: list[dict[str, object]],
    summary: str,
    limitations: list[str],
    evidence: list[object],
    sources: list[object],
    issues: list[str],
    simulated: bool,
) -> tuple[list[dict[str, object]], str, list[str]]:
    buckets: dict[str, list[dict[str, object]]] = {section_id: [] for section_id in _OUTLINE_IDS}
    current: str | None = None
    for block in blocks:
        kind = block.get("type")
        if kind == "heading":
            mapped = _canonical_section_id(str(block.get("id") or ""), str(block.get("text") or ""))
            if mapped is not None:
                current = mapped
                continue
            target = current or "findings"
            subheading = {
                "type": "heading",
                "id": str(block.get("id") or _heading_id(str(block.get("text") or ""))),
                "text": str(block.get("text") or "").strip(),
                "level": 3,
            }
            if subheading["text"]:
                buckets[target].append(subheading)
            continue
        if kind == "callout":
            mapped = _canonical_section_id("", str(block.get("title") or ""))
            if mapped is not None and (current is None or current != mapped):
                buckets[mapped].append(block)
                continue
        target = current or "findings"
        buckets[target].append(block)

    for section_id in _OUTLINE_IDS:
        buckets[section_id] = _dedupe_blocks(buckets[section_id])

    resolved_limitations = list(limitations)
    if simulated and not any("simulated" in line.lower() for line in resolved_limitations):
        resolved_limitations.append("This run was simulated.")

    citable = _citable_sources(sources, evidence)
    if _has_snippet_only(citable, evidence) and not any(
        "snippet_only" in line.lower() for line in resolved_limitations
    ):
        resolved_limitations.append(
            "Some passages are snippet_only because the page fetch did not succeed."
        )

    if not buckets["summary"]:
        if summary:
            buckets["summary"].append({"type": "paragraph", "text": summary})
        else:
            first_prose = _first_paragraph(buckets["findings"]) or _first_paragraph(buckets["evidence"])
            if first_prose:
                buckets["summary"].append({"type": "paragraph", "text": first_prose})
    elif summary and not _contains_text(buckets["summary"], summary):
        buckets["summary"].insert(0, {"type": "paragraph", "text": summary})

    canonical_summary = summary or _first_paragraph(buckets["summary"]) or ""

    if not buckets["findings"]:
        if canonical_summary:
            buckets["findings"].append({"type": "paragraph", "text": canonical_summary})
        else:
            buckets["findings"].append({"type": "paragraph", "text": "No supported source was stored."})

    if not buckets["evidence"]:
        buckets["evidence"] = _fallback_evidence_blocks(citable, evidence)

    if not buckets["conflict"]:
        conflict_text = (
            "; ".join(issues)
            if issues
            else "No unresolved disagreements were identified across the stored sources."
        )
        buckets["conflict"].append(
            {
                "type": "callout",
                "tone": "conflict",
                "title": "Critic review",
                "body": conflict_text,
            }
        )

    if not buckets["limits"]:
        if resolved_limitations:
            if len(resolved_limitations) == 1:
                buckets["limits"].append({"type": "paragraph", "text": resolved_limitations[0]})
            else:
                buckets["limits"].append({"type": "list", "items": list(resolved_limitations)})
        else:
            buckets["limits"].append(
                {"type": "paragraph", "text": "No additional limitations were recorded."}
            )
    elif resolved_limitations:
        existing_limits_text = _plain(buckets["limits"]).lower()
        missing_limits = [
            line for line in resolved_limitations if line.lower() not in existing_limits_text
        ]
        if missing_limits:
            buckets["limits"].append({"type": "list", "items": missing_limits})

    if not buckets["sources"]:
        buckets["sources"] = _fallback_sources_blocks(citable)

    assembled: list[dict[str, object]] = []
    for section_id in _OUTLINE_IDS:
        assembled.append(
            {
                "type": "heading",
                "id": section_id,
                "text": _OUTLINE_LABELS[section_id],
            }
        )
        assembled.extend(buckets[section_id])
    return assembled, canonical_summary, resolved_limitations


def _canonical_section_id(raw_id: str, heading: str) -> str | None:
    for candidate in (raw_id, heading):
        cleaned = re.sub(r"[^a-z0-9]+", " ", candidate.lower()).strip()
        if cleaned in _SECTION_ALIASES:
            return _SECTION_ALIASES[cleaned]
    return None


def _citable_sources(sources: list[object], evidence: list[object]) -> list[object]:
    by_source: dict[str, list[object]] = {}
    for item in evidence:
        by_source.setdefault(_attr(item, "source_id"), []).append(item)
    citable: list[object] = []
    for source in sources:
        rows = by_source.get(_attr(source, "id"), [])
        statuses = {_attr(row, "support_status") for row in rows}
        if not rows or "unsupported" in statuses:
            continue
        if statuses <= {"supported", "snippet_only"}:
            citable.append(source)
    return citable


def _has_snippet_only(citable: list[object], evidence: list[object]) -> bool:
    citable_ids = {_attr(source, "id") for source in citable}
    return any(
        _attr(row, "source_id") in citable_ids and _attr(row, "support_status") == "snippet_only"
        for row in evidence
    )


def _fallback_evidence_blocks(
    citable: list[object], evidence: list[object]
) -> list[dict[str, object]]:
    by_source: dict[str, list[object]] = {}
    for item in evidence:
        by_source.setdefault(_attr(item, "source_id"), []).append(item)
    blocks: list[dict[str, object]] = []
    for source in citable:
        sid = _attr(source, "id")
        rows = by_source.get(sid, [])
        passage = next((_attr(row, "passage").strip() for row in rows if _attr(row, "passage").strip()), "")
        if passage:
            blocks.append({"type": "paragraph", "text": f"{passage} {_cite(sid)}"})
    if not blocks:
        return [{"type": "paragraph", "text": "No supported evidence passages were stored."}]
    return blocks


def _fallback_sources_blocks(citable: list[object]) -> list[dict[str, object]]:
    if not citable:
        return [{"type": "paragraph", "text": "No citable sources were stored."}]
    items: list[str] = []
    for source in citable:
        sid = _attr(source, "id")
        title = _attr(source, "title") or _attr(source, "url") or sid
        items.append(f"{title} {_cite(sid)}")
    return [{"type": "list", "items": items}]


def _first_paragraph(blocks: list[dict[str, object]]) -> str:
    for block in blocks:
        if block.get("type") == "paragraph" and isinstance(block.get("text"), str) and block["text"].strip():
            return str(block["text"]).strip()
        if block.get("type") == "callout":
            body = str(block.get("body") or block.get("text") or "").strip()
            if body:
                return body
    return ""


def _contains_text(blocks: list[dict[str, object]], target: str) -> bool:
    needle = target.strip()
    return bool(needle) and needle in _plain(blocks)


def _supplied_markdown(payload: dict[str, object]) -> str:
    for key in ("markdown", "report_markdown"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _all_blocks(
    payload: dict[str, object],
    *,
    supplied_markdown: str = "",
    title: str = "",
) -> list[dict[str, object]]:
    from_sections = _blocks_from_sections(payload.get("sections"))
    primary = _blocks(payload.get("blocks"))
    combined = _merge_blocks(from_sections, primary) if from_sections else primary
    extra: list[dict[str, object]] = []
    body = payload.get("body")
    if isinstance(body, str) and _is_prose(body):
        extra.append({"type": "paragraph", "text": body.strip()})
    else:
        extra.extend(_blocks_from_value(body, ""))
    for key in ("content", "text"):
        value = payload.get(key)
        if isinstance(value, str) and _is_prose(value):
            extra.append({"type": "paragraph", "text": value.strip()})
        elif isinstance(value, (list, dict)):
            extra.extend(_blocks_from_value(value, ""))
    for key, value in payload.items():
        if key in _META_KEYS:
            continue
        mapped = _canonical_section_id(str(key), "")
        label = _OUTLINE_LABELS[mapped] if mapped else ""
        if not label and not _is_prose(value if isinstance(value, str) else ""):
            if not isinstance(value, (list, dict)):
                continue
        extra.extend(
            _blocks_from_value(
                value,
                label or str(key).replace("_", " ").title(),
                section_id=mapped,
            )
        )
    merged = _merge_blocks(combined, extra)
    if supplied_markdown:
        if not _has_prose(merged):
            merged = _blocks_from_markdown(supplied_markdown, title=title)
        elif not _CITE.findall(_plain(merged)) and _CITE.findall(supplied_markdown):
            merged = _blocks_from_markdown(supplied_markdown, title=title)
    return merged


def _blocks_from_sections(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        blocks: list[dict[str, object]] = []
        for key, entry in value.items():
            mapped = _canonical_section_id(str(key), "")
            label = _OUTLINE_LABELS[mapped] if mapped else str(key).replace("_", " ").title()
            blocks.extend(_blocks_from_value(entry, label, section_id=mapped))
        return blocks
    if not isinstance(value, list):
        return []
    blocks = []
    for entry in value:
        if isinstance(entry, dict):
            blocks.extend(_section_dict_to_blocks(entry, ""))
        elif isinstance(entry, str) and _is_prose(entry):
            blocks.append({"type": "paragraph", "text": entry.strip()})
    return blocks


def _blocks_from_markdown(markdown: str, *, title: str = "") -> list[dict[str, object]]:
    """Parse Markdown into structured blocks so site rendering and .md stay unified."""

    blocks: list[dict[str, object]] = []
    paragraph_lines: list[str] = []
    list_items: list[str] = []
    quote_lines: list[str] = []

    def flush_paragraph() -> None:
        if paragraph_lines:
            text = " ".join(line.strip() for line in paragraph_lines if line.strip()).strip()
            if text:
                blocks.append({"type": "paragraph", "text": text})
            paragraph_lines.clear()

    def flush_list() -> None:
        if list_items:
            blocks.append({"type": "list", "items": list(list_items)})
            list_items.clear()

    def flush_quote() -> None:
        if quote_lines:
            body = "\n".join(quote_lines).strip()
            if body:
                blocks.append({"type": "callout", "tone": "findings", "title": "Note", "body": body})
            quote_lines.clear()

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            flush_paragraph()
            flush_list()
            flush_quote()
            continue
        heading_match = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading_match:
            flush_paragraph()
            flush_list()
            flush_quote()
            hashes, heading_text = heading_match.groups()
            heading_text = heading_text.strip()
            if len(hashes) == 1 and title and heading_text.lower() == title.lower():
                continue
            mapped = _canonical_section_id("", heading_text)
            block: dict[str, object] = {
                "type": "heading",
                "id": mapped or _heading_id(heading_text),
                "text": heading_text,
            }
            if len(hashes) >= 3 and mapped is None:
                block["level"] = 3
            blocks.append(block)
            continue
        list_match = re.match(r"^(?:[-*+]|\d+\.)\s+(.+)$", line)
        if list_match:
            flush_paragraph()
            flush_quote()
            item = list_match.group(1).strip()
            if item:
                list_items.append(item)
            continue
        quote_match = re.match(r"^>\s?(.*)$", line)
        if quote_match:
            flush_paragraph()
            flush_list()
            quote_lines.append(quote_match.group(1).strip())
            continue
        flush_list()
        flush_quote()
        paragraph_lines.append(line)

    flush_paragraph()
    flush_list()
    flush_quote()
    return blocks


def _has_prose(blocks: list[dict[str, object]]) -> bool:
    for block in blocks:
        if block.get("type") == "heading":
            continue
        if _plain([block]).strip():
            return True
    return False


def _plain(blocks: list[dict[str, object]]) -> str:
    parts: list[str] = []
    for block in blocks:
        parts.append(str(block.get("text") or ""))
        parts.append(str(block.get("body") or ""))
        items = block.get("items")
        if isinstance(items, list):
            parts.extend(str(item) for item in items)
        rows = block.get("rows")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list):
                    parts.extend(str(cell) for cell in row)
    return "\n".join(parts)


def _merge_blocks(
    primary: list[dict[str, object]],
    extra: list[dict[str, object]],
) -> list[dict[str, object]]:
    if not _has_prose(primary):
        return _dedupe_blocks(extra)
    have = _plain(primary)
    merged = list(primary)
    for block in extra:
        if block.get("type") == "heading":
            continue
        text = _plain([block]).strip()
        tokens = _CITE.findall(text)
        if text and text not in have and (not tokens or any(token not in have for token in tokens)):
            merged.append(block)
            have = f"{have}\n{text}"
    return merged


def _dedupe_blocks(blocks: list[dict[str, object]]) -> list[dict[str, object]]:
    seen: set[str] = set()
    kept: list[dict[str, object]] = []
    for block in blocks:
        key = f"{block.get('type')}:{_plain([block]).strip()}"
        if not _plain([block]).strip() or key in seen:
            continue
        seen.add(key)
        kept.append(block)
    return kept


def _is_prose(value: object) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(text) and (" " in text or "{{" in text)


def _blocks_from_value(
    value: object,
    fallback_title: str,
    *,
    section_id: str | None = None,
) -> list[dict[str, object]]:
    if isinstance(value, str):
        if not _is_prose(value):
            return []
        blocks: list[dict[str, object]] = []
        if fallback_title or section_id:
            blocks.append(
                {
                    "type": "heading",
                    "id": section_id or _heading_id(fallback_title),
                    "text": fallback_title or _OUTLINE_LABELS.get(section_id or "", ""),
                }
            )
        blocks.append({"type": "paragraph", "text": value.strip()})
        return blocks
    if isinstance(value, dict):
        return _section_dict_to_blocks(value, fallback_title, section_id=section_id)
    if isinstance(value, list):
        if value and all(isinstance(item, str) for item in value):
            items = [str(item).strip() for item in value if str(item).strip()]
            if not items:
                return []
            blocks = []
            if fallback_title or section_id:
                blocks.append(
                    {
                        "type": "heading",
                        "id": section_id or _heading_id(fallback_title),
                        "text": fallback_title or _OUTLINE_LABELS.get(section_id or "", ""),
                    }
                )
            blocks.append({"type": "list", "items": items})
            return blocks
        blocks = []
        for item in value:
            blocks.extend(_blocks_from_value(item, fallback_title, section_id=section_id))
        return blocks
    return []


def _section_dict_to_blocks(
    item: dict[str, object],
    fallback_title: str,
    *,
    section_id: str | None = None,
) -> list[dict[str, object]]:
    kind = item.get("type") or item.get("kind")
    if kind in _BLOCK_TYPES:
        return _blocks([item])
    raw_id = str(item.get("id") or section_id or "").strip()
    label = ""
    for key in ("heading", "label", "name", "title"):
        candidate = item.get(key)
        if isinstance(candidate, str) and candidate.strip():
            label = candidate.strip()
            break
    mapped = _canonical_section_id(raw_id, label or fallback_title)
    label = label or fallback_title or (_OUTLINE_LABELS[mapped] if mapped else "")

    inner: list[dict[str, object]] = []
    nested_blocks = item.get("blocks")
    if isinstance(nested_blocks, list) and nested_blocks:
        inner.extend(_blocks(nested_blocks))
    for key in ("text", "content", "body", "paragraph", "markdown"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            inner.append({"type": "paragraph", "text": value.strip()})
    paragraphs = item.get("paragraphs")
    if isinstance(paragraphs, list):
        for entry in paragraphs:
            if isinstance(entry, str) and entry.strip():
                inner.append({"type": "paragraph", "text": entry.strip()})
    for key in ("items", "bullets", "points"):
        value = item.get(key)
        if isinstance(value, list):
            rendered: list[str] = []
            for entry in value:
                if isinstance(entry, str) and entry.strip():
                    rendered.append(entry.strip())
                elif isinstance(entry, dict):
                    nested = _prose_from_section(entry)
                    if nested:
                        rendered.append(nested)
            if rendered:
                inner.append({"type": "list", "items": rendered})

    inner = _dedupe_blocks(inner)
    blocks: list[dict[str, object]] = []
    if (label or mapped) and inner:
        blocks.append(
            {
                "type": "heading",
                "id": mapped or raw_id or _heading_id(label),
                "text": label or _OUTLINE_LABELS.get(mapped or "", ""),
            }
        )
    blocks.extend(inner)
    return blocks


def _prose_from_section(item: dict[str, object]) -> str:
    parts: list[str] = []
    for key in ("text", "content", "body", "paragraph", "markdown"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    for key in ("paragraphs", "items", "bullets", "points"):
        value = item.get(key)
        if not isinstance(value, list):
            continue
        for entry in value:
            if isinstance(entry, str) and entry.strip():
                parts.append(entry.strip())
            elif isinstance(entry, dict):
                nested = _prose_from_section(entry)
                if nested:
                    parts.append(nested)
    unique: list[str] = []
    for part in parts:
        if part not in unique:
            unique.append(part)
    return "\n\n".join(unique)


def _report_payload(raw: object) -> dict[str, object]:
    if isinstance(raw, BaseModel):
        dumped = raw.model_dump()
        return dumped if isinstance(dumped, dict) else {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ReportValidationError("model output is not a report") from exc
    if isinstance(raw, dict):
        nested = raw.get("report")
        if isinstance(nested, dict) and "title" not in raw and "markdown" not in raw:
            return nested
        return raw
    raise ReportValidationError("model output is not a report")


def _blocks(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        lifted: list[object] = []
        for key, item in value.items():
            mapped = _canonical_section_id(str(key), "")
            heading = _OUTLINE_LABELS[mapped] if mapped else ""
            if isinstance(item, str):
                lifted.append({"id": mapped or str(key), "heading": heading, "text": item})
            elif isinstance(item, dict):
                copied = dict(item)
                copied.setdefault("id", mapped or str(key))
                if "heading" not in copied and heading:
                    copied["heading"] = heading
                lifted.append(copied)
        value = lifted
    if not isinstance(value, list):
        return []
    blocks: list[dict[str, object]] = []
    for item in value:
        if isinstance(item, str):
            if _is_prose(item):
                blocks.append({"type": "paragraph", "text": item.strip()})
            continue
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or item.get("kind") or "paragraph")
        heading = item.get("heading") if isinstance(item.get("heading"), str) else ""
        if kind not in _BLOCK_TYPES:
            kind = "heading" if heading and not _prose_from_section(item) else "paragraph"
        prose = _prose_from_section(item)
        if heading and kind != "heading":
            blocks.append(
                {
                    "type": "heading",
                    "id": _canonical_section_id(str(item.get("id") or ""), heading) or _heading_id(heading),
                    "text": heading.strip(),
                }
            )
        block: dict[str, object] = {"type": kind if kind in _BLOCK_TYPES else "paragraph"}
        if block["type"] == "heading":
            label = heading.strip() if heading else (prose.strip() if prose else "")
            if label:
                block["text"] = label
        elif block["type"] == "callout":
            title = item.get("title")
            block["title"] = title.strip() if isinstance(title, str) and title.strip() else "Note"
            body = item.get("body") if isinstance(item.get("body"), str) else ""
            if not body.strip() and prose:
                body = prose
            if body.strip():
                block["body"] = body.strip()
            tone = item.get("tone")
            allowed = {"findings", "conflict", "limitation", "method"}
            block["tone"] = tone if isinstance(tone, str) and tone in allowed else "findings"
        elif block["type"] == "table":
            caption = item.get("caption")
            block["caption"] = caption.strip() if isinstance(caption, str) else ""
            columns = item.get("columns")
            rows = item.get("rows")
            if isinstance(columns, list) and isinstance(rows, list):
                block["columns"] = [str(col) for col in columns]
                block["rows"] = [
                    [str(cell) for cell in row] for row in rows if isinstance(row, list)
                ]
        elif block["type"] == "list":
            items = item.get("items")
            if isinstance(items, list):
                rendered: list[str] = []
                for entry in items:
                    if isinstance(entry, str) and entry.strip():
                        rendered.append(entry.strip())
                    elif isinstance(entry, dict):
                        nested = _prose_from_section(entry)
                        if nested:
                            rendered.append(nested)
                if rendered:
                    block["items"] = rendered
        elif prose:
            block["text"] = prose
        identifier = item.get("id")
        if isinstance(identifier, str) and identifier.strip():
            block["id"] = identifier.strip()
        elif block["type"] == "heading" and isinstance(block.get("text"), str):
            block["id"] = _heading_id(str(block["text"]))
        if _plain([block]).strip():
            blocks.append(block)
    return blocks


def _heading_id(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return slug or "section"


def _limitations(value: object) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return []


def _safe_report_error(exc: BaseException) -> str:
    """A repair or run message with no model document and no key material."""

    if isinstance(exc, ReportValidationError):
        text = str(exc)
    elif isinstance(exc, KeyError):
        text = "report is missing a required field"
    else:
        text = type(exc).__name__
    text = _SECRET.sub("[redacted]", text)
    if "input_value" in text or text.startswith("{") or len(text) > 240:
        return "report did not match the required shape"
    return text or "report did not match the required shape"


def _safe_provider_error(exc: BaseException) -> str:
    """A redacted provider error message with no key material."""

    text = str(exc).strip()
    if not text:
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            text = "provider request timed out"
        else:
            text = "provider request failed"
    text = _SECRET.sub("[redacted]", text)
    text = _AUTH_HEADER.sub(r"\1[redacted]", text)
    if len(text) > 240:
        text = text[:237].rstrip() + "..."
    return text or "provider request failed"


def _coverage(draft: Draft) -> dict[str, int]:
    """Count factual prose units across report blocks and how many carry citations."""

    claims = 0
    cited = 0
    current = "summary"
    for block in draft.blocks:
        kind = block.get("type")
        if kind == "heading":
            mapped = _canonical_section_id(str(block.get("id") or ""), str(block.get("text") or ""))
            if mapped is not None:
                current = mapped
            continue
        if current == "sources":
            continue
        units = _block_units(block)
        for unit in units:
            cleaned = unit.strip()
            if not cleaned or cleaned in _PLACEHOLDER_LINES:
                continue
            has_cite = bool(_CITE.search(cleaned))
            if current in {"summary", "findings", "evidence"}:
                claims += 1
                if has_cite:
                    cited += 1
            elif has_cite:
                claims += 1
                cited += 1
    return {"cited": cited, "claims": claims}


def _block_units(block: dict[str, object]) -> list[str]:
    kind = block.get("type")
    if kind == "paragraph":
        text = block.get("text")
        return [text] if isinstance(text, str) else []
    if kind == "callout":
        body = block.get("body") or block.get("text")
        return [body] if isinstance(body, str) else []
    if kind == "list":
        items = block.get("items")
        return [str(item) for item in items] if isinstance(items, list) else []
    if kind == "table":
        rows = block.get("rows")
        if not isinstance(rows, list):
            return []
        return [" ".join(str(cell) for cell in row) for row in rows if isinstance(row, list)]
    return []


def _run_model(run: object) -> str | None:
    llm_model = getattr(run, "llm_model", None)
    if isinstance(llm_model, str) and llm_model.strip():
        return llm_model.strip()
    configuration = getattr(run, "configuration", None)
    if isinstance(configuration, dict):
        raw = configuration.get("model")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _attr(item: object, field: str) -> str:
    if isinstance(item, dict):
        value = item.get(field)
    else:
        value = getattr(item, field, None)
    return "" if value is None else str(value)


def _issues(output: object) -> list[str]:
    if isinstance(output, dict) and isinstance(output.get("unresolved"), list):
        return [str(item) for item in output["unresolved"]]
    return []
