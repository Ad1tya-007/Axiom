"""Write the report from accepted evidence. The question thread and tool logs stay out."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.citations import ReportValidationError, validate_report
from app.domain.state_machine import RunStatus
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


@dataclass(frozen=True)
class Draft:
    title: str
    summary: str
    markdown: str
    blocks: list[dict[str, object]]
    limitations: list[str]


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
        raw = provider.complete_structured(Draft, _messages(evidence, issues, error))
        try:
            draft = _as_draft(raw)
            validate_report(
                markdown=draft.markdown,
                blocks=draft.blocks,
                limitations=draft.limitations,
                sources=sources,
                evidence=evidence,
            )
        except ReportValidationError as exc:
            error = str(exc)
            last = exc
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
            validate_report(
                markdown=draft.markdown,
                blocks=draft.blocks,
                limitations=draft.limitations,
                sources=sources,
                evidence=evidence,
            )
        else:
            draft = compose_draft(
                provider if provider is not None else _EmptyProvider(),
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
    if isinstance(raw, dict):
        return Draft(
            title=str(raw["title"]),
            summary=str(raw["summary"]),
            markdown=str(raw["markdown"]),
            blocks=list(raw["blocks"]),
            limitations=list(raw["limitations"]),
        )
    raise ReportValidationError("model output is not a report")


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


class _EmptyProvider:
    def complete_structured(self, schema: object, messages: list[dict[str, str]], *, fault: str | None = None) -> object:
        del schema, messages, fault
        raise ReportValidationError("model output is not a report")
