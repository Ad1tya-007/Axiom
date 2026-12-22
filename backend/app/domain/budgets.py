"""Run budgets and error classes.

Caps come from the run config. Tool-call exhaustion carries the summary the
run screen shows in the failure banner. This module does not persist anything.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from pydantic import ValidationError

from app.domain.schemas import RunConfig

TOOL_CALL_CAPS = {"tight": 12, "standard": 30, "extended": 60}
DEPTH_BUDGET_SOURCE_TARGETS: dict[tuple[str, str], int] = {
    ("survey", "tight"): 2,
    ("survey", "standard"): 2,
    ("survey", "extended"): 3,
    ("standard", "tight"): 2,
    ("standard", "standard"): 3,
    ("standard", "extended"): 4,
    ("deep", "tight"): 2,
    ("deep", "standard"): 3,
    ("deep", "extended"): 4,
}
ITERATION_CAP = 12
PLAN_REPAIR_CAP = 1
REPLAN_CAP = 2
REVISION_CAP = 1
TRANSIENT_ATTEMPT_CAP = 2
WALL_CLOCK = timedelta(minutes=10)
_BACKOFF_BASE = 0.5
_BACKOFF_FACTOR = 2
_BACKOFF_CEILING = 8.0
_TRANSIENT_STATUS = {429, 500, 502, 503, 504}


class ErrorClass(StrEnum):
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    SCHEMA = "schema"
    BUDGET = "budget"
    SYSTEM = "system"


class BudgetExhausted(Exception):
    """A counter or the wall clock passed its cap. ``str(self)`` is the run summary."""

    def __init__(self, summary: str, *, cap: str, limit: int) -> None:
        self.cap = cap
        self.limit = limit
        super().__init__(summary)


class HttpStatusError(Exception):
    def __init__(self, status_code: int, *, retry_after: float | None = None) -> None:
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(f"HTTP {status_code}")


class SchemaValidationError(Exception):
    """The model returned output that does not match the schema."""


class Budget:
    def __init__(self, config: RunConfig, *, started_at: datetime) -> None:
        self.config = config
        self.started_at = started_at
        self.tool_call_cap = TOOL_CALL_CAPS[config.budget]
        self.iteration_cap = ITERATION_CAP
        self.plan_repair_cap = PLAN_REPAIR_CAP
        self.revision_cap = REVISION_CAP
        self.transient_attempt_cap = TRANSIENT_ATTEMPT_CAP
        self.wall_clock = WALL_CLOCK
        self.tool_calls = 0
        self.iterations = 0
        self.plan_repairs = 0
        self.revisions: dict[str, int] = {}

    @classmethod
    def from_config(cls, config: RunConfig, *, started_at: datetime) -> Budget:
        return cls(config, started_at=started_at)

    @property
    def remaining_tool_calls(self) -> int:
        return max(0, self.tool_call_cap - self.tool_calls)

    def consume_tool_call(self) -> int:
        if self.tool_calls >= self.tool_call_cap:
            raise BudgetExhausted(
                f"Tool budget exhausted after {self.tool_call_cap} calls.",
                cap="tool_calls",
                limit=self.tool_call_cap,
            )
        self.tool_calls += 1
        return self.tool_calls

    def consume_iteration(self) -> int:
        if self.iterations >= self.iteration_cap:
            raise BudgetExhausted(
                f"Orchestration iteration budget exhausted after {self.iteration_cap} iterations.",
                cap="iterations",
                limit=self.iteration_cap,
            )
        self.iterations += 1
        return self.iterations

    def consume_plan_repair(self) -> int:
        if self.plan_repairs >= self.plan_repair_cap:
            raise BudgetExhausted(
                f"Plan repair budget exhausted after {self.plan_repair_cap} repair.",
                cap="plan_repairs",
                limit=self.plan_repair_cap,
            )
        self.plan_repairs += 1
        return self.plan_repairs

    def consume_revision(self, task_id: str) -> int:
        used = self.revisions.get(task_id, 0)
        if used >= self.revision_cap:
            raise BudgetExhausted(
                f"Evidence revision budget exhausted for {task_id} after {self.revision_cap} revision.",
                cap="revisions",
                limit=self.revision_cap,
            )
        self.revisions[task_id] = used + 1
        return self.revisions[task_id]

    def check_deadline(self, now: datetime) -> None:
        if now - self.started_at >= self.wall_clock:
            raise BudgetExhausted(
                "Wall-clock budget exhausted after 10 minutes.",
                cap="wall_clock",
                limit=10,
            )


@dataclass(frozen=True)
class RetrievalPlan:
    """Depth- and budget-scaled retrieval targets for one research task."""

    target_sources: int
    search_max_results: int
    search_depth: Literal["basic", "advanced"]


def retrieval_plan_for_task(
    budget: Budget,
    *,
    remaining_tasks: int = 1,
) -> RetrievalPlan:
    """Scale per-task source count and search depth to run depth and remaining tool budget.

    Reserves 1 tool call for `web_search` and allocates the remaining fair share of
    `budget.remaining_tool_calls` across unfinished research tasks so earlier tasks
    do not starve later tasks or prematurely exhaust tight/standard/extended caps.
    """

    desired = DEPTH_BUDGET_SOURCE_TARGETS.get(
        (budget.config.depth, budget.config.budget),
        2,
    )
    tasks_left = max(1, remaining_tasks)
    remaining_calls = budget.remaining_tool_calls
    search_depth: Literal["basic", "advanced"] = (
        "advanced" if budget.config.depth == "deep" else "basic"
    )
    if remaining_calls <= 1:
        return RetrievalPlan(
            target_sources=0,
            search_max_results=1,
            search_depth=search_depth,
        )
    per_task_calls = max(2, remaining_calls // tasks_left)
    affordable_fetches = max(1, per_task_calls - 1)
    target_sources = max(1, min(desired, affordable_fetches, remaining_calls - 1))
    search_max_results = min(8, max(2, target_sources + 2))
    return RetrievalPlan(
        target_sources=target_sources,
        search_max_results=search_max_results,
        search_depth=search_depth,
    )


def classify_error(exc: BaseException) -> ErrorClass:
    if isinstance(exc, BudgetExhausted):
        return ErrorClass.BUDGET
    if isinstance(exc, TimeoutError):
        return ErrorClass.TRANSIENT
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        if status in _TRANSIENT_STATUS:
            return ErrorClass.TRANSIENT
        return ErrorClass.PERMANENT
    if isinstance(exc, (SchemaValidationError, ValidationError)):
        return ErrorClass.SCHEMA
    text = f"{type(exc).__name__} {exc}".lower()
    if any(token in text for token in ("postgres", "asyncpg", "operationalerror")):
        return ErrorClass.SYSTEM
    return ErrorClass.PERMANENT


def should_retry(exc: BaseException, attempts_used: int) -> bool:
    """Transient tool errors may be tried twice. Permanent errors are not retried."""

    return classify_error(exc) is ErrorClass.TRANSIENT and attempts_used < TRANSIENT_ATTEMPT_CAP


def backoff_delay(
    attempt: int,
    *,
    retry_after: float | None = None,
    jitter: float | None = None,
) -> float:
    """Seconds to wait after a transient failure.

    ``attempt`` is how many tries have already run. The second try is the last.
    Full jitter draws uniformly from zero up to the exponential delay, which
    is capped at 8 seconds. ``Retry-After`` replaces that draw and is also capped.
    """

    if attempt >= TRANSIENT_ATTEMPT_CAP:
        raise BudgetExhausted(
            f"Transient tool attempts exhausted after {TRANSIENT_ATTEMPT_CAP} attempts.",
            cap="transient_attempts",
            limit=TRANSIENT_ATTEMPT_CAP,
        )
    if retry_after is not None:
        return min(_BACKOFF_CEILING, max(0.0, float(retry_after)))
    unit = random.random() if jitter is None else min(1.0, max(0.0, jitter))
    ceiling = min(_BACKOFF_CEILING, _BACKOFF_BASE * (_BACKOFF_FACTOR ** (attempt - 1)))
    return unit * ceiling
