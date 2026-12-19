"""Legal run-status transitions.

``transition`` is pure. Persisting a compare-and-set update belongs in the
repository layer, not here.
"""

from __future__ import annotations

from enum import StrEnum


class RunStatus(StrEnum):
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    WAITING_PLAN_APPROVAL = "WAITING_PLAN_APPROVAL"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SYNTHESIZING = "SYNTHESIZING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class RunEvent(StrEnum):
    START_PLANNING = "start_planning"
    ACCEPT_PLAN = "accept_plan"
    SUBMIT_PLAN_FOR_APPROVAL = "submit_plan_for_approval"
    APPROVE_PLAN = "approve_plan"
    REPLAN = "replan"
    FAIL = "fail"
    CANCEL = "cancel"
    SUBMIT_FOR_APPROVAL = "submit_for_approval"
    PAUSE = "pause"
    RESUME = "resume"
    APPROVE = "approve"
    REVISE = "revise"
    COMPLETE = "complete"


class InvalidTransition(Exception):
    """The event is not legal from the current persisted status."""

    def __init__(self, current: RunStatus, event: RunEvent) -> None:
        self.current = current
        self.event = event
        super().__init__(f"Cannot apply {event.value} while the run is {current.value}.")


class FrontendStatus:
    """JSON status and phase strings the existing run screen already renders."""

    def __init__(self, status: str, phase: str) -> None:
        self.status = status
        self.phase = phase

    def __iter__(self):
        yield self.status
        yield self.phase

    def __eq__(self, other: object) -> bool:
        if isinstance(other, tuple) and len(other) == 2:
            return (self.status, self.phase) == other
        return NotImplemented


_TRANSITIONS: dict[tuple[RunStatus, RunEvent], RunStatus] = {
    (RunStatus.CREATED, RunEvent.START_PLANNING): RunStatus.PLANNING,
    (RunStatus.CREATED, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.PLANNING, RunEvent.ACCEPT_PLAN): RunStatus.RUNNING,
    (RunStatus.PLANNING, RunEvent.SUBMIT_PLAN_FOR_APPROVAL): RunStatus.WAITING_PLAN_APPROVAL,
    (RunStatus.PLANNING, RunEvent.FAIL): RunStatus.FAILED,
    (RunStatus.PLANNING, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.APPROVE_PLAN): RunStatus.RUNNING,
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.REPLAN): RunStatus.PLANNING,
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.RUNNING, RunEvent.SUBMIT_FOR_APPROVAL): RunStatus.WAITING_APPROVAL,
    (RunStatus.RUNNING, RunEvent.PAUSE): RunStatus.PAUSED,
    (RunStatus.RUNNING, RunEvent.FAIL): RunStatus.FAILED,
    (RunStatus.RUNNING, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.PAUSED, RunEvent.RESUME): RunStatus.RUNNING,
    (RunStatus.PAUSED, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.WAITING_APPROVAL, RunEvent.APPROVE): RunStatus.SYNTHESIZING,
    (RunStatus.WAITING_APPROVAL, RunEvent.REVISE): RunStatus.RUNNING,
    (RunStatus.WAITING_APPROVAL, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.SYNTHESIZING, RunEvent.COMPLETE): RunStatus.COMPLETED,
    (RunStatus.SYNTHESIZING, RunEvent.FAIL): RunStatus.FAILED,
    (RunStatus.SYNTHESIZING, RunEvent.CANCEL): RunStatus.CANCELLED,
    (RunStatus.FAILED, RunEvent.RESUME): RunStatus.RUNNING,
}

_FAILED_RESUME_TARGETS: frozenset[RunStatus] = frozenset(
    {
        RunStatus.CREATED,
        RunStatus.PLANNING,
        RunStatus.WAITING_PLAN_APPROVAL,
        RunStatus.RUNNING,
        RunStatus.WAITING_APPROVAL,
        RunStatus.SYNTHESIZING,
    }
)

_FRONTEND: dict[RunStatus, FrontendStatus] = {
    RunStatus.CREATED: FrontendStatus("queued", "Queued"),
    RunStatus.PLANNING: FrontendStatus("queued", "Planning"),
    RunStatus.WAITING_PLAN_APPROVAL: FrontendStatus("awaiting_review", "Awaiting plan approval"),
    RunStatus.RUNNING: FrontendStatus("running", "Research"),
    RunStatus.PAUSED: FrontendStatus("paused", "Paused"),
    RunStatus.WAITING_APPROVAL: FrontendStatus("awaiting_review", "Awaiting approval"),
    RunStatus.SYNTHESIZING: FrontendStatus("running", "Synthesizing"),
    RunStatus.COMPLETED: FrontendStatus("completed", "Completed"),
    RunStatus.FAILED: FrontendStatus("failed", "Failed"),
    RunStatus.CANCELLED: FrontendStatus("cancelled", "Cancelled"),
}


def transition(current: RunStatus | str, event: RunEvent | str) -> RunStatus:
    """Return the next persisted status, or raise ``InvalidTransition``."""

    current_status = RunStatus(current)
    run_event = RunEvent(event)
    try:
        return _TRANSITIONS[(current_status, run_event)]
    except KeyError as exc:
        raise InvalidTransition(current_status, run_event) from exc


def transition_failed_resume(current: RunStatus | str, target: RunStatus | str) -> RunStatus:
    """Validate resuming a ``FAILED`` run into its persisted-state target status."""

    current_status = RunStatus(current)
    target_status = RunStatus(target)
    if current_status is not RunStatus.FAILED or target_status not in _FAILED_RESUME_TARGETS:
        raise InvalidTransition(current_status, RunEvent.RESUME)
    return target_status


def frontend_status(current: RunStatus | str) -> FrontendStatus:
    """Map a persisted status to the frontend status word and phase label."""

    return _FRONTEND[RunStatus(current)]
