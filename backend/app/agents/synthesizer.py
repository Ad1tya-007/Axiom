"""Write the report from accepted evidence. The question thread and tool logs stay out."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.providers import get_provider
from app.core.config import get_settings
from app.domain.citations import ReportValidationError, validate_report
from app.domain.state_machine import RunStatus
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
_BLOCK_TYPES = {"paragraph", "heading", "list", "callout", "table"}
_SECRET = re.compile(r"(?i)(?:bearer\s+\S+|sk-[A-Za-z0-9_\-]+)")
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
_SECTION_TITLES = {
    "summary": "Executive summary",
    "executive_summary": "Executive summary",
    "findings": "Findings",
    "evidence": "Evidence",
    "conflict": "Disagreements and uncertainties",
    "disagreements": "Disagreements and uncertainties",
    "uncertainties": "Disagreements and uncertainties",
    "limits": "Limitations",
    "limitations_section": "Limitations",
    "mechanisms": "Underlying mechanisms",
    "open_problems": "Open research problems",
    "sources": "Sources",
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


class ReportSchema(BaseModel):
    """JSON shape sent to the live model. Extra keys are kept for normalization."""

    model_config = ConfigDict(extra="allow")

    title: str = ""
    summary: str = ""
    markdown: str = ""
    content: str = ""
    text: str = ""
    body: str | list[object] | dict[str, object] | None = None
    blocks: list[object] | dict[str, object] | None = None
    sections: list[object] | dict[str, object] | None = None
    limitations: list[object] | str | None = None


def system_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def compose_draft(
    provider: object,
    *,
    evidence: list[object],
    sources: list[object],
    issues: list[str],
    simulated: bool,
) -> Draft:
    """Ask the provider at most twice. The second call includes validation errors."""

    error: str | None = None
    last: ReportValidationError | None = None
    for _ in range(2):
        try:
            raw = provider.complete_structured(ReportSchema, _messages(evidence, issues, error))
            draft = _as_draft(raw)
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
    evidence = await repo.list_evidence(run_id)
    sources = await repo.list_sources(run_id)
    critic = await repo.get_task(run_id, "critic")
    issues = _issues(critic.output_json if critic is not None else None)
    if session.in_transaction():
        await session.commit()
    simulated = get_settings().demo_mode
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
            draft = compose_draft(
                provider if provider is not None else get_provider(),
                evidence=evidence,
                sources=sources,
                issues=issues,
                simulated=simulated,
            )
    except ReportValidationError as exc:
        await repo.fail_run(
            run_id,
            RunStatus.SYNTHESIZING,
            version,
            f"citation validation failed: {exc}",
        )
        return False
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
    for source in sources:
        rows = by_source.get(str(source.id), [])
        statuses = {row.support_status for row in rows}
        if not rows or "unsupported" in statuses:
            continue
        if "snippet_only" in statuses:
            limitations.append("Some passages are snippet_only because the page fetch did not succeed.")
        citable.append(source)
    title = question.strip()[:120] or "Research findings"
    if not citable:
        summary = "No supported source was stored."
        blocks: list[dict[str, object]] = [
            {"type": "heading", "id": "summary", "text": "Executive summary"},
            {"type": "paragraph", "text": summary},
        ]
    else:
        first = citable[0]
        mark = _cite(str(first.id))
        summary = f"The stored sources support the findings. {mark}"
        blocks = [
            {"type": "heading", "id": "summary", "text": "Executive summary"},
            {"type": "paragraph", "text": summary},
            {
                "type": "callout",
                "tone": "findings",
                "title": "Findings",
                "body": f"Accepted passages agree on the recorded claim. {mark}",
            },
            {"type": "heading", "id": "evidence", "text": "Evidence"},
        ]
        for source in citable:
            passage = by_source[str(source.id)][0].passage
            blocks.append(
                {
                    "type": "paragraph",
                    "text": f"{passage} {_cite(str(source.id))}",
                }
            )
    conflict = issues[0] if issues else "No unresolved disagreements."
    blocks.extend(
        [
            {
                "type": "callout",
                "tone": "conflict",
                "title": "Disagreements and uncertainties",
                "body": conflict,
            },
            {
                "type": "callout",
                "tone": "limitation",
                "title": "Limitations",
                "body": " ".join(limitations) or "No extra limitations were recorded.",
            },
            {"type": "heading", "id": "sources", "text": "Sources"},
            {
                "type": "list",
                "items": [f"{source.title} {_cite(str(source.id))}" for source in citable],
            },
        ]
    )
    for block in blocks:
        if block["type"] not in _BLOCK_TYPES:
            raise ReportValidationError("unsupported block")
    markdown = _markdown(title, summary, blocks)
    return Draft(title=title, summary=summary, markdown=markdown, blocks=blocks, limitations=limitations)


def _cite(source_id: str) -> str:
    return "{{" + source_id + "}}"


def _markdown(title: str, summary: str, blocks: list[dict[str, object]]) -> str:
    lines = [f"# {title}", "", summary, ""]
    for block in blocks:
        kind = block["type"]
        if kind == "heading":
            lines.extend([f"## {block['text']}", ""])
        elif kind == "paragraph":
            lines.extend([str(block["text"]), ""])
        elif kind == "callout":
            lines.extend([f"### {block['title']}", str(block["body"]), ""])
        elif kind == "list":
            lines.extend([f"- {item}" for item in block.get("items", [])])
            lines.append("")
    if not any(str(block.get("text")) == "Sources" for block in blocks):
        lines.extend(["## Sources", ""])
    return "\n".join(lines).strip() + "\n"


def _messages(evidence: list[object], issues: list[str], error: str | None) -> list[dict[str, str]]:
    passages = []
    for item in evidence:
        if isinstance(item, dict):
            passage = str(item.get("passage", ""))
            source_id = str(item.get("source_id", ""))
        else:
            passage = str(getattr(item, "passage", ""))
            source_id = str(getattr(item, "source_id", ""))
        passages.append(f"{passage} (source {source_id})")
    outline = ", ".join(item["label"] for item in _OUTLINE)
    user = "\n".join(
        [
            "Accepted evidence:",
            "\n".join(passages) or "None.",
            "Unresolved issues:",
            "\n".join(issues) or "None.",
            f"Outline: {outline}",
        ]
    )
    if error:
        user = f"{user}\nValidation errors:\n{error}"
    return [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": user},
    ]


def _as_draft(raw: object) -> Draft:
    if isinstance(raw, Draft):
        return raw
    payload = _report_payload(raw)
    title = str(payload.get("title") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    limitations = _limitations(payload.get("limitations"))
    blocks = _all_blocks(payload)
    supplied = _supplied_markdown(payload)
    if not supplied and not _has_prose(blocks):
        raise ReportValidationError("report is missing the body")
    if not title:
        title = "Research findings"
    markdown = supplied or _markdown(title, summary, blocks).strip()
    if _missing_citations(markdown, blocks):
        markdown = _markdown(title, summary, blocks).strip()
    return Draft(
        title=title,
        summary=summary or title,
        markdown=markdown if markdown.endswith("\n") else markdown + "\n",
        blocks=blocks,
        limitations=limitations,
    )


def _supplied_markdown(payload: dict[str, object]) -> str:
    for key in ("markdown", "report_markdown"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _missing_citations(markdown: str, blocks: list[dict[str, object]]) -> bool:
    in_blocks = set(_CITE.findall(_plain(blocks)))
    in_markdown = set(_CITE.findall(markdown))
    return bool(in_blocks - in_markdown)


def _all_blocks(payload: dict[str, object]) -> list[dict[str, object]]:
    primary = _blocks(payload.get("blocks"))
    extra: list[dict[str, object]] = []
    extra.extend(_blocks_from_value(payload.get("sections"), ""))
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
    summary = payload.get("summary")
    if isinstance(summary, str) and _is_substantial(summary):
        extra.append({"type": "paragraph", "text": summary.strip()})
    for key, value in payload.items():
        if key in _META_KEYS or key in {"content", "body"}:
            continue
        label = _SECTION_TITLES.get(str(key), "")
        if not label and not _is_prose(value if isinstance(value, str) else ""):
            if not isinstance(value, (list, dict)):
                continue
        extra.extend(_blocks_from_value(value, label or str(key).replace("_", " ").title()))
    return _merge_blocks(primary, extra)


def _has_prose(blocks: list[dict[str, object]]) -> bool:
    return bool(_plain(blocks).strip())


def _plain(blocks: list[dict[str, object]]) -> str:
    parts: list[str] = []
    for block in blocks:
        parts.append(str(block.get("text") or ""))
        parts.append(str(block.get("body") or ""))
        items = block.get("items")
        if isinstance(items, list):
            parts.extend(str(item) for item in items)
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
        text = _plain([block])
        tokens = _CITE.findall(text)
        if text.strip() and text not in have and (not tokens or any(token not in have for token in tokens)):
            merged.append(block)
            have = f"{have}\n{text}"
    return merged


def _dedupe_blocks(blocks: list[dict[str, object]]) -> list[dict[str, object]]:
    seen: set[str] = set()
    kept: list[dict[str, object]] = []
    for block in blocks:
        text = _plain([block]).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        kept.append(block)
    return kept


def _is_prose(value: object) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(text) and (" " in text or "{{" in text)


def _is_substantial(value: str) -> bool:
    text = value.strip()
    if "{{" in text or len(text) >= 280:
        return True
    return text.count(". ") >= 2


def _blocks_from_value(value: object, fallback_title: str) -> list[dict[str, object]]:
    if isinstance(value, str):
        if not _is_prose(value):
            return []
        blocks: list[dict[str, object]] = []
        if fallback_title:
            blocks.append({"type": "heading", "text": fallback_title})
        blocks.append({"type": "paragraph", "text": value.strip()})
        return blocks
    if isinstance(value, dict):
        return _section_dict_to_blocks(value, fallback_title)
    if isinstance(value, list):
        blocks = []
        for item in value:
            blocks.extend(_blocks_from_value(item, fallback_title))
        return blocks
    return []


def _section_dict_to_blocks(item: dict[str, object], fallback_title: str) -> list[dict[str, object]]:
    kind = item.get("type") or item.get("kind")
    if kind in _BLOCK_TYPES:
        return _blocks([item])
    label = ""
    for key in ("heading", "label", "name", "title"):
        candidate = item.get(key)
        if isinstance(candidate, str) and candidate.strip():
            label = candidate.strip()
            break
    label = label or fallback_title
    prose = _prose_from_section(item)
    blocks: list[dict[str, object]] = []
    if label and prose:
        blocks.append({"type": "heading", "text": label})
    if prose:
        blocks.append({"type": "paragraph", "text": prose})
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
            if isinstance(item, str):
                lifted.append({"id": str(key), "heading": _SECTION_TITLES.get(str(key), ""), "text": item})
            elif isinstance(item, dict):
                copied = dict(item)
                copied.setdefault("id", str(key))
                if "heading" not in copied and str(key) in _SECTION_TITLES:
                    copied["heading"] = _SECTION_TITLES[str(key)]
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
            blocks.append({"type": "heading", "text": heading.strip()})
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
        elif prose:
            block["text"] = prose
        identifier = item.get("id")
        if isinstance(identifier, str) and identifier.strip():
            block["id"] = identifier.strip()
        elif block["type"] == "heading" and isinstance(block.get("text"), str):
            block["id"] = _heading_id(str(block["text"]))
        items = item.get("items")
        if isinstance(items, list) and block["type"] == "list":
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


def _coverage(draft: Draft) -> dict[str, int]:
    texts = [draft.markdown, *[block.get("text", "") for block in draft.blocks]]
    claims = 0
    cited = 0
    for text in texts:
        if not isinstance(text, str):
            continue
        count = text.count("{{")
        if count:
            claims += 1
            cited += count
    return {"cited": cited, "claims": claims}


def _issues(output: object) -> list[str]:
    if isinstance(output, dict) and isinstance(output.get("unresolved"), list):
        return [str(item) for item in output["unresolved"]]
    return []
