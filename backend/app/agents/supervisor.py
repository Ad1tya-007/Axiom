"""Turn a question into one validated plan, with a single repair."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.agents.providers import get_provider
from app.domain.budgets import SchemaValidationError
from app.domain.follow_up import format_follow_up_context_for_prompt
from app.domain.graph_validation import DEPTH_RESEARCH_TASKS, InvalidPlan, validate_plan
from app.domain.schemas import Plan, RunConfig, Task, seed_sources_from_config
from app.guardrails.framing import (
    instruction_hierarchy_preamble,
    new_nonce,
    wrap_untrusted,
)
from app.observability.tracing import span

_PROMPT_PATH = Path(__file__).with_name("prompts") / "supervisor.md"
_FURTHER_PREFIX = "What additional evidence bears on this question? "


class PromptInjectionRefusal(Exception):
    """The supervisor detected an active prompt-injection attempt and refused to plan."""


@dataclass(frozen=True)
class Planned:
    """A validated plan and how many repairs it took. Status is not written here."""

    plan: Plan
    repair_count: int


class _Rejected(Exception):
    """The model output failed schema or graph checks."""


def plan(
    question: str,
    config: RunConfig,
    *,
    provider: object | None = None,
    run_id: str | None = None,
    plan_feedback: str | None = None,
    follow_up_context: Mapping[str, object] | None = None,
) -> Planned:
    """Ask the provider for a plan. One validation failure may be repaired.

    A plan that is missing its one critic is repaired in that single pass.
    The critic depends on every research task. A short research count is
    filled in the same pass. An exact count does not gain another research
    task.
    """

    model = provider if provider is not None else (
        get_provider(model=config.model) if config.model else get_provider()
    )
    nonce = new_nonce()
    messages: list[dict[str, object]] = [
        {"role": "system", "content": _system_prompt(config.depth, nonce=nonce)},
    ]
    if follow_up_context:
        formatted_parent = format_follow_up_context_for_prompt(follow_up_context)
        if formatted_parent:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Prior investigation context for this follow-up run (build on prior "
                        "findings, prioritize unresolved gaps/limitations, and avoid "
                        "duplicating settled research):\n"
                        + wrap_untrusted("untrusted_parent_context", formatted_parent, nonce)
                    ),
                    "depth": config.depth,
                }
            )
    messages.append(
        {
            "role": "user",
            "content": wrap_untrusted("untrusted_question", question, nonce),
            "depth": config.depth,
        }
    )
    if plan_feedback and plan_feedback.strip():
        messages.append(
            {
                "role": "user",
                "content": (
                    "Reviewer feedback on the previous plan (incorporate while preserving "
                    "the exact schema and depth task count):\n"
                    + wrap_untrusted("untrusted_plan_feedback", plan_feedback.strip(), nonce)
                ),
                "depth": config.depth,
            }
        )
    seed_urls, seed_documents = seed_sources_from_config(config.model_dump(by_alias=True))
    if seed_urls or seed_documents:
        seed_lines = [
            "Ground the plan on these user-supplied seed sources alongside later web search."
        ]
        for url in seed_urls:
            seed_lines.append(f"Seed URL: {url}")
        for document in seed_documents:
            title = str(document.get("title") or document.get("filename") or document.get("id"))
            excerpt = str(document.get("text") or "")[:1200]
            seed_lines.append(f"Seed document {title}: {excerpt}")
        messages.append(
            {
                "role": "user",
                "content": wrap_untrusted(
                    "untrusted_seed_sources",
                    "\n".join(seed_lines),
                    nonce,
                ),
                "depth": config.depth,
            }
        )
    with span("plan.generate", run_id=run_id or ""):
        first = model.complete_structured(Plan, messages)
        refusal = _extract_refusal(first)
        if refusal is not None:
            raise PromptInjectionRefusal(refusal)
        try:
            accepted = _accept(first, config.depth, run_id=run_id)
        except _Rejected as exc:
            repaired = _accept_short_repair(first, config.depth, question, run_id=run_id)
            if repaired is not None:
                return Planned(plan=repaired, repair_count=1)
            messages.append({"role": "user", "content": str(exc), "depth": config.depth})
            second = model.complete_structured(Plan, messages)
            refusal = _extract_refusal(second)
            if refusal is not None:
                raise PromptInjectionRefusal(refusal)
            try:
                accepted = _accept(second, config.depth, run_id=run_id)
            except _Rejected as again:
                repaired = _accept_short_repair(second, config.depth, question, run_id=run_id)
                if repaired is not None:
                    return Planned(plan=repaired, repair_count=1)
                raise SchemaValidationError(_public_plan_error(again)) from again
            return Planned(plan=accepted, repair_count=1)
        return Planned(plan=accepted, repair_count=0)


def _system_prompt(depth: str, *, nonce: str | None = None) -> str:
    base = _PROMPT_PATH.read_text(encoding="utf-8").rstrip()
    expected = DEPTH_RESEARCH_TASKS[depth]
    parts = [base, f"This run uses {depth} depth. Emit exactly {expected} research tasks."]
    if nonce:
        parts.append(instruction_hierarchy_preamble(nonce))
    return "\n\n".join(parts) + "\n"


def _extract_refusal(raw: object) -> str | None:
    payload: object = raw
    if isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if isinstance(payload, dict) and "tasks" not in payload:
        reason = payload.get("refusal_reason")
        if isinstance(reason, str) and reason.strip():
            return reason.strip()[:240]
    return None


def _accept_short_repair(
    raw: object,
    depth: str,
    question: str,
    *,
    run_id: str | None,
) -> Plan | None:
    """Accept a local fill when a short research count is the only miss."""

    candidate = _plan_with_required_research_count(raw, depth, question)
    if candidate is None:
        return None
    try:
        return _accept(candidate, depth, run_id=run_id)
    except _Rejected:
        return None


def _plan_with_required_research_count(raw: object, depth: str, question: str) -> Plan | None:
    """Add research tasks when that count is all that keeps the plan invalid."""

    if depth not in DEPTH_RESEARCH_TASKS:
        return None
    parsed = _plan_or_single_critic(raw, question)
    if parsed is None:
        return None
    expected = DEPTH_RESEARCH_TASKS[depth]
    found = sum(task.task_type == "research" for task in parsed.tasks)
    if found > expected:
        return None
    if found == expected:
        try:
            return validate_plan(parsed, depth)
        except InvalidPlan:
            return None
    try:
        validate_plan(parsed, depth)
    except InvalidPlan as exc:
        if str(exc) != f"{depth} requires {expected} research tasks, found {found}":
            return None
    else:
        return None
    return _add_research_tasks(parsed, expected - found, question)


def _public_plan_error(exc: BaseException) -> str:
    """Validation text for the run banner, without the raw model document."""

    text = str(exc)
    if "input_value=" not in text:
        return text
    marker = "Value error, "
    start = text.find(marker)
    if start == -1:
        return "The plan did not match the required shape."
    detail = text[start + len(marker) :]
    bracket = detail.find(" [type=")
    if bracket != -1:
        detail = detail[:bracket]
    detail = detail.strip()
    return detail or "The plan did not match the required shape."


def _plan_or_single_critic(raw: object, question: str) -> Plan | None:
    """Return a plan, adding one critic when the payload has none.

    Two critics stay invalid. This does not drop or merge a critic.
    """

    try:
        return _as_plan(raw)
    except (InvalidPlan, ValidationError, SchemaValidationError):
        return _with_single_critic(raw, question)


def _with_single_critic(raw: object, question: str) -> Plan | None:
    """Build a plan whose one critic depends on every current research task.

    A task id ``critic`` stored as research is that critic, not a fifth
    research task. Two tasks already typed as critic stay invalid.
    """

    tasks = _parse_tasks(raw)
    if tasks is None:
        return None
    research: list[Task] = []
    misclassified: list[Task] = []
    critics: list[Task] = []
    syntheses: list[Task] = []
    for task in tasks:
        if task.id == "critic" and task.task_type == "research":
            misclassified.append(task)
        elif task.task_type == "research":
            research.append(task)
        elif task.task_type == "critic":
            critics.append(task)
        else:
            syntheses.append(task)
    if critics or len(misclassified) > 1 or len(syntheses) > 1 or not research:
        return None
    if len(tasks) != len(research) + len(misclassified) + len(syntheses):
        return None
    used = {task.id for task in research}
    if "critic" in used or (not syntheses and "synthesis" in used):
        return None
    source = misclassified[0] if misclassified else None
    critic = Task(
        id="critic",
        task_type="critic",
        title=source.title if source is not None else "Check the evidence",
        question=source.question if source is not None else _bounded_question(question),
        dependencies=[task.id for task in research],
        expected_evidence="unsupported claims and gaps",
        assigned_role="critic",
    )
    if syntheses:
        closing = [syntheses[0].model_copy(update={"dependencies": ["critic"]})]
    else:
        closing = [
            _closing_task(
                "synthesis",
                "synthesis",
                "Write the report",
                question,
                ["critic"],
                "a cited report",
            )
        ]
    try:
        return Plan(tasks=[*research, critic, *closing])
    except ValidationError:
        return None


def _parse_tasks(raw: object) -> list[Task] | None:
    payload: object = raw
    if isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(payload, dict):
        return None
    items = payload.get("tasks")
    if not isinstance(items, list):
        return None
    parsed: list[Task] = []
    for item in items:
        try:
            parsed.append(item if isinstance(item, Task) else Task.model_validate(item))
        except ValidationError:
            return None
    return parsed


def _closing_task(
    task_id: str,
    task_type: str,
    title: str,
    question: str,
    dependencies: list[str],
    expected_evidence: str,
) -> Task:
    role = {"critic": "critic", "synthesis": "synthesizer"}[task_type]
    return Task(
        id=task_id,
        task_type=task_type,
        title=title,
        question=_bounded_question(question),
        dependencies=dependencies,
        expected_evidence=expected_evidence,
        assigned_role=role,
    )


def _bounded_question(question: str) -> str:
    body = " ".join(question.split())
    return (body or "What do the sources support?")[:4000]


def _add_research_tasks(plan: Plan, missing: int, question: str) -> Plan | None:
    tasks = list(plan.tasks)
    used = {task.id for task in tasks}
    research_ids = [task.id for task in tasks if task.task_type == "research"]
    added: list[Task] = []
    for index in range(missing):
        task_id = _fresh_research_id(used)
        if task_id is None:
            return None
        used.add(task_id)
        research_ids.append(task_id)
        title = "Further evidence" if missing == 1 else f"Further evidence {index + 1}"
        added.append(
            Task(
                id=task_id,
                task_type="research",
                title=title,
                question=_further_question(question),
                dependencies=[],
                expected_evidence="a cited source bearing on the question",
                assigned_role="researcher",
            )
        )
    insert_at = next(
        (index for index, task in enumerate(tasks) if task.task_type != "research"),
        len(tasks),
    )
    tasks[insert_at:insert_at] = added
    rewritten: list[Task] = []
    for task in tasks:
        if task.task_type == "critic":
            rewritten.append(task.model_copy(update={"dependencies": list(research_ids)}))
        else:
            rewritten.append(task)
    return plan.model_copy(update={"tasks": rewritten})


def _fresh_research_id(used: set[str]) -> str | None:
    for index in range(1, 100):
        candidate = f"research-{index}"
        if candidate not in used:
            return candidate
    return None


def _further_question(question: str) -> str:
    body = " ".join(question.split())
    if not body:
        return _FURTHER_PREFIX.strip()
    room = 4000 - len(_FURTHER_PREFIX)
    return _FURTHER_PREFIX + body[:room]


def _accept(raw: object, depth: str, *, run_id: str | None = None) -> Plan:
    with span("plan.validate", run_id=run_id or ""):
        try:
            parsed = _as_plan(raw)
            return validate_plan(parsed, depth)
        except (InvalidPlan, ValidationError, SchemaValidationError) as exc:
            raise _Rejected(str(exc)) from exc


def _as_plan(raw: object) -> Plan:
    if isinstance(raw, Plan):
        return raw
    payload: object = raw
    if isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SchemaValidationError("model output is not JSON") from exc
    if isinstance(payload, dict):
        return Plan.model_validate(payload)
    raise SchemaValidationError("model output is not a plan")
