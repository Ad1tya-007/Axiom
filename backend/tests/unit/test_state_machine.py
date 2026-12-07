import pytest

from app.domain.state_machine import (
    InvalidTransition,
    RunEvent,
    RunStatus,
    frontend_status,
    transition,
)

LEGAL = [
    (RunStatus.CREATED, RunEvent.START_PLANNING, RunStatus.PLANNING),
    (RunStatus.CREATED, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.PLANNING, RunEvent.ACCEPT_PLAN, RunStatus.RUNNING),
    (RunStatus.PLANNING, RunEvent.FAIL, RunStatus.FAILED),
    (RunStatus.PLANNING, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.RUNNING, RunEvent.SUBMIT_FOR_APPROVAL, RunStatus.WAITING_APPROVAL),
    (RunStatus.RUNNING, RunEvent.PAUSE, RunStatus.PAUSED),
    (RunStatus.RUNNING, RunEvent.FAIL, RunStatus.FAILED),
    (RunStatus.RUNNING, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.PAUSED, RunEvent.RESUME, RunStatus.RUNNING),
    (RunStatus.PAUSED, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.WAITING_APPROVAL, RunEvent.APPROVE, RunStatus.SYNTHESIZING),
    (RunStatus.WAITING_APPROVAL, RunEvent.REVISE, RunStatus.RUNNING),
    (RunStatus.WAITING_APPROVAL, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.SYNTHESIZING, RunEvent.COMPLETE, RunStatus.COMPLETED),
    (RunStatus.SYNTHESIZING, RunEvent.FAIL, RunStatus.FAILED),
    (RunStatus.SYNTHESIZING, RunEvent.CANCEL, RunStatus.CANCELLED),
]

ILLEGAL = [
    (RunStatus.COMPLETED, RunEvent.RESUME),
    (RunStatus.FAILED, RunEvent.START_PLANNING),
    (RunStatus.CANCELLED, RunEvent.PAUSE),
    (RunStatus.WAITING_APPROVAL, RunEvent.COMPLETE),
    (RunStatus.PAUSED, RunEvent.SUBMIT_FOR_APPROVAL),
    (RunStatus.CREATED, RunEvent.ACCEPT_PLAN),
]


@pytest.mark.parametrize(("current", "event", "expected"), LEGAL)
def test_legal_edges(current: RunStatus, event: RunEvent, expected: RunStatus) -> None:
    assert transition(current, event) is expected


@pytest.mark.parametrize(("current", "event"), ILLEGAL)
def test_illegal_edges(current: RunStatus, event: RunEvent) -> None:
    with pytest.raises(InvalidTransition) as raised:
        transition(current, event)
    assert raised.value.current is current
    assert raised.value.event is event


def test_terminal_statuses_reject_every_event() -> None:
    for current in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED):
        for event in RunEvent:
            with pytest.raises(InvalidTransition):
                transition(current, event)


def test_frontend_labels() -> None:
    assert (frontend_status(RunStatus.WAITING_APPROVAL).status, frontend_status(RunStatus.WAITING_APPROVAL).phase) == (
        "awaiting_review",
        "Awaiting approval",
    )
    assert (frontend_status(RunStatus.SYNTHESIZING).status, frontend_status(RunStatus.SYNTHESIZING).phase) == (
        "running",
        "Synthesizing",
    )
    assert frontend_status(RunStatus.CREATED) == ("queued", "Queued")
    assert frontend_status(RunStatus.PLANNING) == ("queued", "Planning")
    assert frontend_status(RunStatus.RUNNING) == ("running", "Research")
    assert frontend_status(RunStatus.PAUSED) == ("paused", "Paused")
    assert frontend_status(RunStatus.COMPLETED) == ("completed", "Completed")
    assert frontend_status(RunStatus.FAILED) == ("failed", "Failed")
    assert frontend_status(RunStatus.CANCELLED) == ("cancelled", "Cancelled")
