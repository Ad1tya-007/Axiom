"""Citation checks, then one model judgment. The run stays RUNNING."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.providers import DemoProvider, get_provider
from app.domain.citations import check_citation
from app.domain.state_machine import RunStatus
from app.evaluation.cost import capture_usage
from app.evaluation.runner import is_explicitly_simulated
from app.guardrails.framing import (
    instruction_hierarchy_preamble,
    new_nonce,
    wrap_untrusted,
)
from app.observability.tracing import emit
from app.persistence.repositories import ResearchRepository, TransitionConflict

_PROMPT_PATH = Path(__file__).with_name("prompts") / "critic.md"
_CRITIC_LEASE = timedelta(seconds=60)
_MAX_SOURCE_CHARS = 4_000
_MAX_TOTAL_PAGE_CHARS = 24_000


class Judgment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_support: Literal["supports", "contradicts", "unclear"]
    confidence_label: Literal["model_estimated"]
    injection_detected: bool = False
    injection_note: str = ""


def system_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


async def critique_pending(session: AsyncSession) -> bool:
    """Critique one run whose research tasks are all finished."""

    repo = ResearchRepository(session)
    for run in await repo.list_by_status(RunStatus.RUNNING.value):
        tasks = await repo.list_tasks(run.id)
        if _ready_for_critic(tasks):
            if session.in_transaction():
                await session.commit()
            await critique(session, run.id)
            return True
    if session.in_transaction():
        await session.commit()
    return False


async def critique(
    session: AsyncSession,
    run_id,
    *,
    revision_for: Callable[[], str | None] | None = None,
    provider: object | None = None,
) -> dict[str, object]:
    """Check citations. A revision request adds one research task and waits."""

    emit("agent.critic", run_id=str(run_id))
    repo = ResearchRepository(session)
    if session.in_transaction():
        await session.commit()
    claimed = await repo.claim_critic_task(
        run_id,
        now=datetime.now(timezone.utc),
        lease=_CRITIC_LEASE,
    )
    if claimed is None:
        return {}
    run = await repo.get_run(run_id)
    tasks = await repo.list_tasks(run_id)
    evidence = await repo.list_evidence(run_id)
    sources = await repo.list_sources(run_id)
    if session.in_transaction():
        await session.commit()
    by_source = {source.id: source for source in sources}
    source_ids = {source.id for source in sources}
    unresolved: list[str] = []
    judgments: list[dict[str, object]] = []
    page_blocks: list[tuple[str, str, str]] = []
    seen_severe_sources: set[object] = set()
    for item in evidence:
        source = by_source.get(item.source_id)
        checked = check_citation(
            passage=item.passage,
            excerpt=source.excerpt if source is not None else "",
            evidence_url=source.url if source is not None else None,
            source_url=source.url if source is not None else None,
            source_in_run=item.source_id in source_ids and source is not None and source.run_id == run_id,
            content_hash=source.content_hash if source is not None else None,
            retrieved_at=source.retrieved_at if source is not None else None,
        )
        await repo.set_evidence_support(item.id, checked.support_status)
        if not checked.ok:
            unresolved.extend(f"{item.id}: {issue}" for issue in checked.issues)
        if source is not None:
            page_blocks.append((str(source.id), source.domain, source.excerpt))
            meta = source.metadata_json if isinstance(source.metadata_json, dict) else {}
            if meta.get("injection_severity") == "high" and source.id not in seen_severe_sources:
                seen_severe_sources.add(source.id)
                unresolved.append(
                    f"Severe prompt-injection text was detected and redacted in source {source.domain}; "
                    "verify evidence before approving synthesis."
                )
        judgments.append(
            {
                "evidence_id": str(item.id),
                "support_status": checked.support_status,
                "confidence": 0.5,
                "confidence_label": "model_estimated",
            }
        )
    run_model = _run_model(run)
    selected_provider = (
        provider
        if provider is not None
        else (DemoProvider() if is_explicitly_simulated(dict(run.configuration)) else None)
    )
    nonce = new_nonce()
    framed_pages = _format_untrusted_sources(page_blocks, nonce)
    with capture_usage() as usage:
        semantic, model_injection_detected, model_injection_note = _judge(
            selected_provider,
            run.question,
            framed_pages,
            nonce=nonce,
            model=run_model,
        )
    if usage.total_tokens > 0:
        await repo.add_usage(run_id, tokens=usage.total_tokens, cost_estimate=usage.cost_usd)
    if model_injection_detected:
        detail = f" ({model_injection_note})" if model_injection_note else ""
        unresolved.append(
            f"Critic detected potential prompt injection in retrieved source text{detail}; "
            "verify evidence before approving synthesis."
        )
    injection_flagged = bool(seen_severe_sources) or model_injection_detected
    for judgment in judgments:
        judgment["semantic_support"] = semantic
    failed = [task.id for task in tasks if task.task_type == "research" and task.status == "failed"]
    if failed:
        unresolved.append("failed research tasks: " + ", ".join(failed))
    requested = revision_for() if revision_for is not None else None
    ignored: list[str] = []
    if requested:
        revision_id = f"{requested}-revision"
        if any(task.id == revision_id for task in tasks):
            ignored.append(requested)
            unresolved.append(f"ignored a second revision request for {requested}")
        else:
            original = next(task for task in tasks if task.id == requested)
            await repo.create_task(
                run_id=run_id,
                task_id=revision_id,
                task_type="research",
                title=f"Revision of {original.title}",
                question=original.question,
                dependencies=[requested],
                assigned_worker="researcher",
            )
            async with session.begin():
                created = await repo.get_task(run_id, revision_id)
                if created is not None and original.status == "completed":
                    created.status = "ready"
            await repo.release_critic_task(
                run_id,
                claimed.id,
                expected_attempt=claimed.attempt_count,
                expected_version=claimed.version,
            )
            return _summary(
                unresolved,
                failed,
                judgments,
                ignored,
                revised=True,
                injection_detected=injection_flagged,
            )
    output = _summary(
        unresolved,
        failed,
        judgments,
        ignored,
        revised=False,
        injection_detected=injection_flagged,
    )
    output["messages"] = [
        {"role": "system", "content": _critic_system_prompt(nonce)},
        {"role": "user", "content": "Untrusted page text:\n" + framed_pages},
    ]
    try:
        await repo.commit_task_success(
            run_id=run_id,
            task_id=claimed.id,
            output=output,
            sources=[],
            evidence=[],
            expected_attempt=claimed.attempt_count,
            expected_version=claimed.version,
        )
    except TransitionConflict:
        return {}
    return output


def _ready_for_critic(tasks: list) -> bool:
    research = [task for task in tasks if task.task_type == "research"]
    critic = next((task for task in tasks if task.task_type == "critic"), None)
    if not research or critic is None or critic.status == "completed":
        return False
    return all(task.status in {"completed", "failed"} for task in research)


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


def _critic_system_prompt(nonce: str) -> str:
    return f"{system_prompt().rstrip()}\n\n{instruction_hierarchy_preamble(nonce)}\n"


def _format_untrusted_sources(
    page_blocks: list[tuple[str, str, str]],
    nonce: str,
) -> str:
    rendered: list[str] = []
    budget = _MAX_TOTAL_PAGE_CHARS
    for source_id, domain, excerpt in page_blocks:
        if budget <= 0:
            break
        trimmed = excerpt[: min(_MAX_SOURCE_CHARS, budget)]
        budget -= len(trimmed)
        rendered.append(
            wrap_untrusted(
                "untrusted_web_source",
                trimmed,
                nonce,
                attrs={"id": source_id, "domain": domain},
            )
        )
    return "\n".join(rendered)


def _judge(
    provider: object | None,
    question: str,
    framed_pages: str,
    *,
    nonce: str,
    model: str | None = None,
) -> tuple[str, bool, str]:
    selected = provider if provider is not None else (
        get_provider(model=model) if model else get_provider()
    )
    messages = [
        {"role": "system", "content": _critic_system_prompt(nonce)},
        {
            "role": "user",
            "content": wrap_untrusted("untrusted_question", question, nonce),
            "depth": "survey",
        },
        {"role": "user", "content": "Untrusted page text:\n" + framed_pages},
    ]
    try:
        raw = selected.complete_structured(Judgment, messages)
    except Exception:
        return "unclear", False, ""
    if isinstance(raw, Judgment) and raw.semantic_support in {"supports", "contradicts", "unclear"}:
        note = " ".join(raw.injection_note.split()).strip()[:200]
        return raw.semantic_support, bool(raw.injection_detected), note
    if isinstance(raw, str) and raw in {"supports", "contradicts", "unclear"}:
        return raw, False, ""
    return "unclear", False, ""


def _summary(
    unresolved: list[str],
    failed: list[str],
    judgments: list[dict[str, object]],
    ignored: list[str],
    *,
    revised: bool,
    injection_detected: bool = False,
) -> dict[str, object]:
    return {
        "summary": _summary_text(unresolved, failed),
        "unresolved": unresolved,
        "failed_tasks": failed,
        "judgments": judgments,
        "revisions_ignored": ignored,
        "revision_pending": revised,
        "injection_detected": injection_detected,
    }


def _summary_text(unresolved: list[str], failed: list[str]) -> str:
    parts = ["Citation check finished."]
    if failed:
        parts.append("Failed research tasks: " + ", ".join(failed) + ".")
    if unresolved:
        parts.append(f"{len(unresolved)} unresolved issues.")
    else:
        parts.append("No unresolved issues.")
    return " ".join(parts)
