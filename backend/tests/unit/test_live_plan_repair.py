"""Live OpenAI JSON, not the repair helper, for a standard plan.

The mocked response is the chat-completions body ``LiveLlm`` parses. A plan
that already has the standard research count still has to gain one critic.
"""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from app.agents.providers.live_llm import LiveLlm
from app.agents.supervisor import plan
from app.core.config import load_settings
from app.domain.budgets import SchemaValidationError
from app.domain.graph_validation import validate_plan
from app.domain.schemas import Plan, RunConfig

QUESTION = (
    "How effective is multi-agent collaboration compared to single-agent "
    "architectures for solving complex reasoning tasks, and what are the "
    "trade-offs in accuracy, cost, and latency?"
)
_KEY = "sk-test-not-real"


def _config() -> RunConfig:
    return RunConfig(depth="standard", sources="mixed", budget="standard")


def _task(task_id: str, task_type: str, role: str, dependencies: list[str]) -> dict[str, object]:
    return {
        "id": task_id,
        "task_type": task_type,
        "title": task_id,
        "question": "What is known about this part?",
        "expected_evidence": "a cited source",
        "assigned_role": role,
        "dependencies": dependencies,
    }


def _research(index: int, dependencies: list[str] | None = None) -> dict[str, object]:
    return _task(f"research-{index}", "research", "researcher", dependencies or [])


def _exact_standard_without_critic() -> dict[str, object]:
    """Four research tasks. The last depends on research-2 and research-3."""

    return {
        "tasks": [
            _research(1),
            _research(2, ["research-1"]),
            _research(3, ["research-1"]),
            _research(4, ["research-2", "research-3"]),
        ]
    }


def _openai(payloads: list[object]) -> tuple[LiveLlm, dict[str, object]]:
    bodies = [item if isinstance(item, str) else json.dumps(item) for item in payloads]
    state: dict[str, object] = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] = int(state["calls"]) + 1
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {_KEY}"
        index = min(int(state["calls"]) - 1, len(bodies) - 1)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": bodies[index]}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 5},
            },
        )

    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )
    return LiveLlm(settings, transport=httpx.MockTransport(handler)), state


def _assert_one_critic_over_research(result_plan: Plan) -> None:
    validate_plan(result_plan, "standard")
    research = [task for task in result_plan.tasks if task.task_type == "research"]
    critics = [task for task in result_plan.tasks if task.task_type == "critic"]
    syntheses = [task for task in result_plan.tasks if task.task_type == "synthesis"]
    assert len(research) == 4
    assert len(critics) == 1
    assert len(syntheses) == 1
    assert set(critics[0].dependencies) == {task.id for task in research}
    assert syntheses[0].dependencies == ["critic"]
    for task in research:
        assert "critic" not in task.dependencies


def test_exact_standard_openai_json_without_a_critic_is_repaired() -> None:
    payload = _exact_standard_without_critic()
    with pytest.raises(ValidationError, match="exactly one critic"):
        Plan.model_validate(payload)
    provider, state = _openai([payload])
    result = plan(QUESTION, _config(), provider=provider)

    assert state["calls"] == 1
    assert result.repair_count == 1
    _assert_one_critic_over_research(result.plan)
    by_id = {task.id: task for task in result.plan.tasks}
    assert by_id["research-4"].dependencies == ["research-2", "research-3"]
    assert by_id["research-2"].dependencies == ["research-1"]


def test_second_openai_response_with_an_exact_count_is_the_repair() -> None:
    provider, state = _openai(["{not-json", _exact_standard_without_critic()])
    result = plan(QUESTION, _config(), provider=provider)

    assert state["calls"] == 2
    assert result.repair_count == 1
    _assert_one_critic_over_research(result.plan)


def test_critic_id_typed_as_research_covers_the_real_research_tasks() -> None:
    short = {
        "tasks": [
            _research(1),
            _research(2, ["research-1"]),
            _research(3, ["research-1"]),
            _task("critic", "research", "researcher", ["research-1", "research-2", "research-3"]),
        ]
    }
    extra = {
        "tasks": [
            *_exact_standard_without_critic()["tasks"],
            _task("critic", "research", "researcher", ["research-1", "research-2", "research-3"]),
        ]
    }
    for payload in (short, extra):
        with pytest.raises(ValidationError, match="exactly one critic"):
            Plan.model_validate(payload)
        provider, state = _openai([payload])
        result = plan(QUESTION, _config(), provider=provider)
        assert state["calls"] == 1
        assert result.repair_count == 1
        _assert_one_critic_over_research(result.plan)
        assert "critic" not in {task.id for task in result.plan.tasks if task.task_type == "research"}


def test_a_valid_openai_plan_is_not_rewritten() -> None:
    research = ["research-1", "research-2", "research-3", "research-4"]
    payload = {
        "tasks": [
            _research(1),
            _research(2),
            _research(3),
            _research(4),
            _task("critic", "critic", "critic", research),
            _task("synthesis", "synthesis", "synthesizer", ["critic"]),
        ]
    }
    provider, state = _openai([payload])
    result = plan(QUESTION, _config(), provider=provider)

    assert state["calls"] == 1
    assert result.repair_count == 0
    _assert_one_critic_over_research(result.plan)


def test_two_critics_from_openai_fail_without_the_raw_payload() -> None:
    payload = {
        "tasks": [
            *_exact_standard_without_critic()["tasks"],
            _task("critic", "critic", "critic", ["research-1", "research-2", "research-3"]),
            _task("critic-2", "critic", "critic", ["research-4"]),
            _task("synthesis", "synthesis", "synthesizer", ["critic"]),
        ]
    }
    provider, state = _openai([payload, payload])
    with pytest.raises(SchemaValidationError, match="exactly one critic") as raised:
        plan(QUESTION, _config(), provider=provider)
    message = str(raised.value)
    assert state["calls"] == 2
    assert "input_value" not in message
    assert _KEY not in message
    assert "research-1" not in message


def test_exact_plan_whose_critic_skips_a_research_task_still_fails() -> None:
    payload = {
        "tasks": [
            *_exact_standard_without_critic()["tasks"],
            _task("critic", "critic", "critic", ["research-1"]),
            _task("synthesis", "synthesis", "synthesizer", ["critic"]),
        ]
    }
    provider, state = _openai([payload, payload])
    with pytest.raises(SchemaValidationError, match="critic must depend on every research task"):
        plan(QUESTION, _config(), provider=provider)
    assert state["calls"] == 2


def test_survey_openai_plan_with_four_research_tasks_still_fails() -> None:
    provider, state = _openai(
        [_exact_standard_without_critic(), _exact_standard_without_critic()]
    )
    with pytest.raises(SchemaValidationError, match="exactly one critic") as raised:
        plan(
            QUESTION,
            RunConfig(depth="survey", sources="mixed", budget="standard"),
            provider=provider,
        )
    assert state["calls"] == 2
    assert "input_value" not in str(raised.value)
