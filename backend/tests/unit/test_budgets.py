from datetime import datetime, timedelta, timezone

import pytest
from pydantic import BaseModel, ValidationError

from app.domain.budgets import (
    Budget,
    BudgetExhausted,
    ErrorClass,
    HttpStatusError,
    SchemaValidationError,
    backoff_delay,
    classify_error,
    should_retry,
)
from app.domain.schemas import RunConfig


def _budget(level: str, *, started_at: datetime | None = None) -> Budget:
    return Budget.from_config(
        RunConfig(depth="survey", sources="mixed", budget=level),
        started_at=started_at or datetime(2026, 12, 7, tzinfo=timezone.utc),
    )


def _exhaust(level: str) -> BudgetExhausted:
    budget = _budget(level)
    cap = budget.tool_call_cap
    for _ in range(cap):
        budget.consume_tool_call()
    with pytest.raises(BudgetExhausted) as raised:
        budget.consume_tool_call()
    return raised.value


def test_tight_exhausts_on_call_13() -> None:
    error = _exhaust("tight")
    assert error.limit == 12
    assert str(error) == "Tool budget exhausted after 12 calls."


def test_standard_exhausts_on_call_31() -> None:
    error = _exhaust("standard")
    assert error.limit == 30
    assert "30" in str(error)


def test_extended_exhausts_on_call_61() -> None:
    error = _exhaust("extended")
    assert error.limit == 60
    assert "60" in str(error)


def test_timeout_is_transient() -> None:
    assert classify_error(TimeoutError("timed out")) is ErrorClass.TRANSIENT


def test_http_429_is_transient() -> None:
    assert classify_error(HttpStatusError(429, retry_after=3)) is ErrorClass.TRANSIENT


def test_http_404_is_permanent() -> None:
    assert classify_error(HttpStatusError(404)) is ErrorClass.PERMANENT
    assert should_retry(HttpStatusError(404), attempts_used=1) is False


def test_schema_validation_error_is_schema() -> None:
    class Sample(BaseModel):
        count: int

    with pytest.raises(ValidationError) as raised:
        Sample(count="nope")
    assert classify_error(raised.value) is ErrorClass.SCHEMA
    assert classify_error(SchemaValidationError("malformed plan")) is ErrorClass.SCHEMA


def test_postgres_connection_error_is_system() -> None:
    assert classify_error(ConnectionError("connection to Postgres failed")) is ErrorClass.SYSTEM


def test_second_plan_repair_is_rejected() -> None:
    budget = _budget("standard")
    assert budget.consume_plan_repair() == 1
    with pytest.raises(BudgetExhausted, match="after 1 repair"):
        budget.consume_plan_repair()


def test_second_revision_of_the_same_task_is_rejected() -> None:
    budget = _budget("standard")
    assert budget.consume_revision("research-1") == 1
    with pytest.raises(BudgetExhausted, match="research-1 after 1 revision"):
        budget.consume_revision("research-1")
    assert budget.consume_revision("research-2") == 1


def test_backoff_uses_full_jitter_and_retry_after() -> None:
    assert backoff_delay(1, jitter=1) == 0.5
    assert backoff_delay(1, jitter=0) == 0
    assert backoff_delay(1, retry_after=3, jitter=1) == 3
    assert backoff_delay(1, retry_after=30, jitter=1) == 8
    with pytest.raises(BudgetExhausted, match="after 2 attempts"):
        backoff_delay(2)
    assert should_retry(TimeoutError(), attempts_used=1) is True
    assert should_retry(TimeoutError(), attempts_used=2) is False


def test_wall_clock_and_iteration_caps() -> None:
    started = datetime(2026, 12, 7, tzinfo=timezone.utc)
    budget = _budget("tight", started_at=started)
    budget.check_deadline(started + timedelta(minutes=9, seconds=59))
    with pytest.raises(BudgetExhausted, match="10 minutes"):
        budget.check_deadline(started + timedelta(minutes=10))
    for _ in range(12):
        budget.consume_iteration()
    with pytest.raises(BudgetExhausted, match="12 iterations"):
        budget.consume_iteration()
