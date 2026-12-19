import pytest

from app.domain.state_machine import (
    InvalidTransition,
    RunEvent,
    RunStatus,
    frontend_status,
    transition,
    transition_failed_resume,
)

LEGAL = [
    (RunStatus.CREATED, RunEvent.START_PLANNING, RunStatus.PLANNING),
    (RunStatus.CREATED, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.PLANNING, RunEvent.ACCEPT_PLAN, RunStatus.RUNNING),
    (RunStatus.PLANNING, RunEvent.SUBMIT_PLAN_FOR_APPROVAL, RunStatus.WAITING_PLAN_APPROVAL),
    (RunStatus.PLANNING, RunEvent.FAIL, RunStatus.FAILED),
    (RunStatus.PLANNING, RunEvent.CANCEL, RunStatus.CANCELLED),
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.APPROVE_PLAN, RunStatus.RUNNING),
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.REPLAN, RunStatus.PLANNING),
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.CANCEL, RunStatus.CANCELLED),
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
    (RunStatus.FAILED, RunEvent.RESUME, RunStatus.RUNNING),
]

ILLEGAL = [
    (RunStatus.COMPLETED, RunEvent.RESUME),
    (RunStatus.FAILED, RunEvent.START_PLANNING),
    (RunStatus.CANCELLED, RunEvent.PAUSE),
    (RunStatus.WAITING_APPROVAL, RunEvent.COMPLETE),
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.COMPLETE),
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.APPROVE),
    (RunStatus.WAITING_PLAN_APPROVAL, RunEvent.PAUSE),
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
    for current in (RunStatus.COMPLETED, RunStatus.CANCELLED):
        for event in RunEvent:
            with pytest.raises(InvalidTransition):
                transition(current, event)


def test_failed_rejects_every_event_except_resume() -> None:
    for event in RunEvent:
        if event is RunEvent.RESUME:
            assert transition(RunStatus.FAILED, event) is RunStatus.RUNNING
            continue
        with pytest.raises(InvalidTransition):
            transition(RunStatus.FAILED, event)


@pytest.mark.parametrize(
    "target",
    [
        RunStatus.CREATED,
        RunStatus.PLANNING,
        RunStatus.WAITING_PLAN_APPROVAL,
        RunStatus.RUNNING,
        RunStatus.WAITING_APPROVAL,
        RunStatus.SYNTHESIZING,
    ],
)
def test_transition_failed_resume_legal_targets(target: RunStatus) -> None:
    assert transition_failed_resume(RunStatus.FAILED, target) is target


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (RunStatus.FAILED, RunStatus.COMPLETED),
        (RunStatus.FAILED, RunStatus.CANCELLED),
        (RunStatus.FAILED, RunStatus.FAILED),
        (RunStatus.FAILED, RunStatus.PAUSED),
        (RunStatus.COMPLETED, RunStatus.RUNNING),
        (RunStatus.CANCELLED, RunStatus.RUNNING),
        (RunStatus.PAUSED, RunStatus.SYNTHESIZING),
    ],
)
def test_transition_failed_resume_rejects_illegal(current: RunStatus, target: RunStatus) -> None:
    with pytest.raises(InvalidTransition):
        transition_failed_resume(current, target)


def test_frontend_labels() -> None:
    assert (
        frontend_status(RunStatus.WAITING_PLAN_APPROVAL).status,
        frontend_status(RunStatus.WAITING_PLAN_APPROVAL).phase,
    ) == (
        "awaiting_review",
        "Awaiting plan approval",
    )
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
