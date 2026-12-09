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


@dataclass(frozen=True)
class Draft:
    title: str
    summary: str
    markdown: str
    blocks: list[dict[str, object]]
    limitations: list[str]


class ReportBlockModel(BaseModel):
    """One block the live model is asked to emit. Extra keys are ignored."""

    model_config = ConfigDict(extra="ignore")

    type: str = "paragraph"
    id: str | None = None
    text: str = ""
    content: str = ""
    title: str = ""
    body: str = ""
    tone: str | None = None
    items: list[str] = Field(default_factory=list)


class ReportSchema(BaseModel):
    """JSON shape sent to the live model. A dataclass has no schema hint."""

    model_config = ConfigDict(extra="ignore")

    title: str = ""
    summary: str = ""
    markdown: str = ""
    blocks: list[ReportBlockModel] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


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
    blocks = _blocks(payload.get("blocks"))
    limitations = _limitations(payload.get("limitations"))
    supplied = str(payload.get("markdown") or "").strip()
    if not supplied and not blocks:
        raise ReportValidationError("report is missing the body")
    markdown = supplied or _markdown(title or "Research findings", summary, blocks).strip()
    if not title:
        title = "Research findings"
    return Draft(
        title=title,
        summary=summary or title,
        markdown=markdown if markdown.endswith("\n") else markdown + "\n",
        blocks=blocks,
        limitations=limitations,
    )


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
    if not isinstance(value, list):
        return []
    blocks: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "paragraph")
        if kind not in _BLOCK_TYPES:
            kind = "paragraph"
        block: dict[str, object] = {"type": kind}
        text = item.get("text") or item.get("content") or ""
        if text:
            block["text"] = str(text)
        title = item.get("title")
        if isinstance(title, str) and title:
            block["title"] = title
        body = item.get("body") or item.get("content")
        if isinstance(body, str) and body and kind == "callout":
            block["body"] = body
        tone = item.get("tone")
        if isinstance(tone, str) and tone:
            block["tone"] = tone
        identifier = item.get("id")
        if isinstance(identifier, str) and identifier:
            block["id"] = identifier
        items = item.get("items")
        if isinstance(items, list):
            block["items"] = [str(entry) for entry in items]
        blocks.append(block)
    return blocks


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
