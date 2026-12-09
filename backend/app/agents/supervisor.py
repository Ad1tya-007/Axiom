"""Turn a question into one validated plan, with a single repair."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.agents.providers import get_provider
from app.domain.budgets import SchemaValidationError
from app.domain.graph_validation import DEPTH_RESEARCH_TASKS, InvalidPlan, validate_plan
from app.domain.schemas import Plan, RunConfig, Task
from app.observability.tracing import span

_PROMPT_PATH = Path(__file__).with_name("prompts") / "supervisor.md"
_FURTHER_PREFIX = "What additional evidence bears on this question? "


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
) -> Planned:
    """Ask the provider for a plan. One validation failure may be repaired.

    A plan that is sound except for a short research-task count is filled to
    the depth's required count. A payload with no critic is given exactly one
    on that same fill, depending on every research task. That fill is the one
    repair.
    """

    model = provider if provider is not None else get_provider()
    messages: list[dict[str, object]] = [
        {"role": "system", "content": _system_prompt(config.depth)},
        {"role": "user", "content": question, "depth": config.depth},
    ]
    with span("plan.generate", run_id=run_id or ""):
        first = model.complete_structured(Plan, messages)
        try:
            accepted = _accept(first, config.depth, run_id=run_id)
        except _Rejected as exc:
            repaired = _accept_short_repair(first, config.depth, question, run_id=run_id)
            if repaired is not None:
                return Planned(plan=repaired, repair_count=1)
            messages.append({"role": "user", "content": str(exc), "depth": config.depth})
            second = model.complete_structured(Plan, messages)
            try:
                accepted = _accept(second, config.depth, run_id=run_id)
            except _Rejected as again:
                repaired = _accept_short_repair(second, config.depth, question, run_id=run_id)
                if repaired is not None:
                    return Planned(plan=repaired, repair_count=1)
                raise SchemaValidationError(str(again)) from again
            return Planned(plan=accepted, repair_count=1)
        return Planned(plan=accepted, repair_count=0)


def _system_prompt(depth: str) -> str:
    base = _PROMPT_PATH.read_text(encoding="utf-8").rstrip()
    expected = DEPTH_RESEARCH_TASKS[depth]
    return f"{base}\n\nThis run uses {depth} depth. Emit exactly {expected} research tasks.\n"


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
    if found >= expected:
        return None
    try:
        validate_plan(parsed, depth)
    except InvalidPlan as exc:
        if str(exc) != f"{depth} requires {expected} research tasks, found {found}":
            return None
    else:
        return None
    return _add_research_tasks(parsed, expected - found, question)


def _plan_or_single_critic(raw: object, question: str) -> Plan | None:
    """Return a plan, adding one critic when the payload has none.

    Two critics stay invalid. This does not drop or merge a critic.
    """

    try:
        return _as_plan(raw)
    except (InvalidPlan, ValidationError, SchemaValidationError):
        return _with_single_critic(raw, question)


def _with_single_critic(raw: object, question: str) -> Plan | None:
    """Build a plan whose one critic depends on every current research task."""

    tasks = _parse_tasks(raw)
    if tasks is None:
        return None
    research = [task for task in tasks if task.task_type == "research"]
    critics = [task for task in tasks if task.task_type == "critic"]
    syntheses = [task for task in tasks if task.task_type == "synthesis"]
    if critics or len(syntheses) > 1 or not research:
        return None
    if len(tasks) != len(research) + len(syntheses):
        return None
    used = {task.id for task in tasks}
    if "critic" in used or (not syntheses and "synthesis" in used):
        return None
    critic = _closing_task(
        "critic",
        "critic",
        "Check the evidence",
        question,
        [task.id for task in research],
        "unsupported claims and gaps",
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
