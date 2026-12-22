"""Depth- and budget-scaled retrieval plans for research tasks."""

from datetime import datetime, timezone

from app.domain.budgets import Budget, retrieval_plan_for_task
from app.domain.schemas import RunConfig


def _budget(depth: str, budget: str, *, used: int = 0) -> Budget:
    item = Budget.from_config(
        RunConfig(depth=depth, sources="mixed", budget=budget),
        started_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
    )
    item.tool_calls = used
    return item


def test_survey_tight_targets_two_sources_with_basic_search() -> None:
    plan = retrieval_plan_for_task(_budget("survey", "tight"), remaining_tasks=3)
    assert plan.target_sources == 2
    assert plan.search_max_results >= 2
    assert plan.search_depth == "basic"


def test_standard_extended_targets_four_sources() -> None:
    plan = retrieval_plan_for_task(_budget("standard", "extended"), remaining_tasks=4)
    assert plan.target_sources == 4
    assert plan.search_depth == "basic"


def test_deep_runs_use_advanced_search_depth() -> None:
    plan = retrieval_plan_for_task(_budget("deep", "standard"), remaining_tasks=6)
    assert plan.target_sources == 3
    assert plan.search_depth == "advanced"


def test_remaining_budget_clamps_later_tasks() -> None:
    plan = retrieval_plan_for_task(_budget("deep", "tight", used=10), remaining_tasks=2)
    assert plan.target_sources == 1
    assert plan.search_max_results >= 1


def test_exhausted_budget_returns_zero_fetches() -> None:
    plan = retrieval_plan_for_task(_budget("survey", "tight", used=12), remaining_tasks=1)
    assert plan.target_sources == 0
