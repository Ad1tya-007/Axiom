import pytest
from pydantic import ValidationError

from app.domain.schemas import (
    ApprovalDecision,
    CalculateInput,
    CreateRunRequest,
    Evidence,
    FetchPageInput,
    Plan,
    Report,
    Source,
    Task,
    ToolCall,
    WebSearchInput,
)


def _task(task_id: str, task_type: str) -> dict[str, object]:
    role = {"research": "researcher", "critic": "critic", "synthesis": "synthesizer"}
    return {
        "id": task_id,
        "task_type": task_type,
        "title": task_id,
        "question": "What does the source say?",
        "dependencies": [],
        "expected_evidence": "a passage from the source",
        "assigned_role": role[task_type],
    }


def _plan(research_count: int, *, critics: int = 1, syntheses: int = 1) -> dict[str, object]:
    tasks = [_task(f"research-{index}", "research") for index in range(1, research_count + 1)]
    tasks.extend(_task("critic" if index == 1 else f"critic-{index}", "critic") for index in range(1, critics + 1))
    tasks.extend(
        _task("synthesis" if index == 1 else f"synthesis-{index}", "synthesis")
        for index in range(1, syntheses + 1)
    )
    return {"tasks": tasks}


def test_four_research_plan_validates() -> None:
    plan = Plan.model_validate(_plan(4))
    assert sum(task.task_type == "research" for task in plan.tasks) == 4
    assert sum(task.task_type == "critic" for task in plan.tasks) == 1
    assert sum(task.task_type == "synthesis" for task in plan.tasks) == 1


@pytest.mark.parametrize("research_count", [2, 7])
def test_research_count_outside_bounds_fails(research_count: int) -> None:
    with pytest.raises(ValidationError):
        Plan.model_validate(_plan(research_count))


def test_second_critic_fails() -> None:
    with pytest.raises(ValidationError):
        Plan.model_validate(_plan(4, critics=2))


def test_unknown_config_depth_fails() -> None:
    with pytest.raises(ValidationError):
        CreateRunRequest.model_validate(
            {
                "question": "How does Postgres replay a WAL record?",
                "config": {"depth": "huge", "sources": "mixed", "budget": "standard"},
            }
        )


def test_empty_question_fails() -> None:
    with pytest.raises(ValidationError):
        CreateRunRequest.model_validate(
            {
                "question": "",
                "config": {"depth": "standard", "sources": "mixed", "budget": "standard"},
            }
        )


def test_create_run_accepts_the_standard_config() -> None:
    request = CreateRunRequest.model_validate(
        {
            "question": "How does Postgres replay a WAL record?",
            "config": {"depth": "standard", "sources": "mixed", "budget": "standard"},
        }
    )
    assert request.config.depth == "standard"
    assert len(request.question) <= 4000


@pytest.mark.parametrize("max_results", [0, 9])
def test_search_max_results_out_of_range_fails(max_results: int) -> None:
    with pytest.raises(ValidationError):
        WebSearchInput.model_validate({"query": "postgres replay", "max_results": max_results})


def test_file_url_fails_as_a_fetch_url() -> None:
    with pytest.raises(ValidationError):
        FetchPageInput.model_validate({"url": "file:///etc/passwd"})


def test_http_fetch_url_and_calculator_bounds() -> None:
    page = FetchPageInput.model_validate({"url": "https://example.org/notes"})
    assert page.url == "https://example.org/notes"
    with pytest.raises(ValidationError):
        CalculateInput.model_validate({"expression": "1+" * 101})
    assert len(CalculateInput(expression="2*(3+4)").expression) <= 200


def test_related_records_reject_extra_fields() -> None:
    Source.model_validate(
        {
            "url": "https://example.org/a",
            "canonical_url": None,
            "title": "Notes",
            "domain": "example.org",
            "publisher": "Example",
            "content_hash": "abc",
            "excerpt": "a passage",
            "fetch_status": "ok",
        }
    )
    Evidence.model_validate(
        {
            "task_id": "research-1",
            "claim": "Replay is bounded.",
            "passage": "a passage",
            "evidence_type": "quote",
            "support_status": "supported",
            "confidence": "0.8",
        }
    )
    ToolCall.model_validate(
        {
            "tool_name": "web_search",
            "idempotency_key": "run:research-1:1:web_search:hash",
            "attempt": 1,
            "status": "started",
            "request": {"query": "postgres replay", "max_results": 3},
        }
    )
    ApprovalDecision.model_validate({"decision": "approve", "note": ""})
    Report.model_validate(
        {
            "markdown": "# Notes",
            "structured_sections": {"summary": "Notes"},
            "citation_map": {},
        }
    )
    with pytest.raises(ValidationError):
        Task.model_validate({**_task("research-1", "research"), "extra": True})
