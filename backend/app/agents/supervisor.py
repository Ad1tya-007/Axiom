"""Turn a question into one validated plan, with a single repair."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.agents.providers.demo import DemoProvider
from app.domain.budgets import SchemaValidationError
from app.domain.graph_validation import InvalidPlan, validate_plan
from app.domain.schemas import Plan, RunConfig

_PROMPT_PATH = Path(__file__).with_name("prompts") / "supervisor.md"


@dataclass(frozen=True)
class Planned:
    """A validated plan and how many repairs it took. Status is not written here."""

    plan: Plan
    repair_count: int


class _Rejected(Exception):
    """The model output failed schema or graph checks."""


def plan(question: str, config: RunConfig, *, provider: object | None = None) -> Planned:
    """Ask the provider for a plan. One validation failure may be repaired."""

    model = provider if provider is not None else DemoProvider()
    system = _PROMPT_PATH.read_text(encoding="utf-8")
    messages: list[dict[str, object]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": question, "depth": config.depth},
    ]
    first = model.complete_structured(Plan, messages)
    try:
        accepted = _accept(first, config.depth)
    except _Rejected as exc:
        messages.append({"role": "user", "content": str(exc), "depth": config.depth})
        second = model.complete_structured(Plan, messages)
        try:
            accepted = _accept(second, config.depth)
        except _Rejected as again:
            raise SchemaValidationError(str(again)) from again
        return Planned(plan=accepted, repair_count=1)
    return Planned(plan=accepted, repair_count=0)


def _accept(raw: object, depth: str) -> Plan:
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
