"""Inject one fault on the first research task of an evaluation run."""

from __future__ import annotations

import os
from contextvars import ContextVar

FAULTS: tuple[str, ...] = (
    "timeout",
    "worker_crash",
    "malformed_output",
    "rate_limit",
    "database_interrupt",
)

FAULT_LABELS: dict[str, str] = {
    "timeout": "Timeout",
    "worker_crash": "Worker crash",
    "malformed_output": "Malformed output",
    "rate_limit": "Rate limit",
    "database_interrupt": "Database interrupt",
}

_STARTED = {"PLANNING", "RUNNING", "PAUSED", "WAITING_APPROVAL", "SYNTHESIZING", "COMPLETED", "FAILED", "CANCELLED"}
_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}
_bound: ContextVar[str | None] = ContextVar("axiom_fault", default=None)
_fired: set[tuple[str, str]] = set()


class UnknownFault(Exception):
    def __init__(self, fault: str) -> None:
        self.fault = fault
        super().__init__(fault)


def configured_fault(configuration: object) -> str | None:
    if not isinstance(configuration, dict):
        return None
    evaluation = configuration.get("evaluation")
    if not isinstance(evaluation, dict):
        return None
    fault = evaluation.get("fault")
    if isinstance(fault, str) and fault in FAULT_LABELS:
        return fault
    return None


def require_fault(fault: str | None) -> str | None:
    if fault is None or fault == "":
        return None
    if fault not in FAULT_LABELS:
        raise UnknownFault(fault)
    return fault


def bind_fault(run_id: str, fault: str | None):
    return _bound.set(f"{run_id}:{fault}" if fault else None)


def reset_fault(token: object) -> None:
    _bound.reset(token)  # type: ignore[arg-type]


def consume_malformed() -> bool:
    """True once, when planning is bound to the malformed-output fault."""

    current = _bound.get()
    if not current or not current.endswith(":malformed_output"):
        return False
    run_id = current[: -len(":malformed_output")]
    return _mark(run_id, "malformed_output")


def take_tool_fault(run_id: str, task_id: str, fault: str | None) -> str | None:
    """Return timeout or rate_limit once for the first research task."""

    if task_id != "research-1" or fault not in {"timeout", "rate_limit"}:
        return None
    if not _mark(run_id, fault):
        return None
    return fault


def pause_path(run_id: str) -> str:
    return f"/tmp/axiom-fault-pause-{run_id}"


def worker_crash_due(run_id: str, task_id: str, fault: str | None) -> bool:
    """Pause once after the first research task's tool returns."""

    if task_id != "research-1" or fault != "worker_crash":
        return False
    return not os.path.exists(pause_path(run_id))


def database_interrupt_due(run_id: str, task_id: str, fault: str | None, completed: bool) -> bool:
    """True once, after the first research task has committed."""

    if task_id != "research-1" or fault != "database_interrupt" or not completed:
        return False
    return _mark(run_id, "database_interrupt")


def recovery_bars(runs: list[object]) -> list[dict[str, object]]:
    """One bar per fault class that has left CREATED. Empty classes are omitted."""

    buckets = {name: {"recovered": 0, "total": 0} for name in FAULTS}
    for run in runs:
        fault = configured_fault(getattr(run, "configuration", None))
        status = str(getattr(run, "status", ""))
        if fault is None or status not in _STARTED:
            continue
        buckets[fault]["total"] += 1
        if status in _TERMINAL:
            buckets[fault]["recovered"] += 1
    bars: list[dict[str, object]] = []
    for name in FAULTS:
        total = buckets[name]["total"]
        if total == 0:
            continue
        bars.append(
            {
                "label": FAULT_LABELS[name],
                "recovered": buckets[name]["recovered"],
                "total": total,
            }
        )
    return bars


def recovery_label(configuration: object) -> str:
    fault = configured_fault(configuration)
    if fault is None:
        return "—"
    return FAULT_LABELS[fault]


def _mark(run_id: str, fault: str) -> bool:
    key = (run_id, fault)
    if key in _fired:
        return False
    _fired.add(key)
    return True
