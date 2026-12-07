import pytest

from app.agents.providers.demo import DemoProvider
from app.agents.supervisor import plan
from app.domain.budgets import ErrorClass, SchemaValidationError, classify_error
from app.domain.graph_validation import validate_plan
from app.domain.schemas import Plan, RunConfig, Task


def _config(depth: str = "survey") -> RunConfig:
    return RunConfig(depth=depth, sources="mixed", budget="standard")


def _task(
    task_id: str,
    task_type: str,
    role: str,
    dependencies: list[str],
) -> Task:
    return Task(
        id=task_id,
        task_type=task_type,
        title=task_id,
        question="What is known?",
        dependencies=dependencies,
        expected_evidence="a cited source",
        assigned_role=role,
    )


def _cycle() -> Plan:
    research = ["research-1", "research-2", "research-3"]
    return Plan(
        tasks=[
            _task("research-1", "research", "researcher", ["research-2"]),
            _task("research-2", "research", "researcher", ["research-1"]),
            _task("research-3", "research", "researcher", []),
            _task("critic", "critic", "critic", research),
            _task("synthesis", "synthesis", "synthesizer", ["critic"]),
        ]
    )


class _Script:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.messages: list[list[dict[str, object]]] = []

    def complete_structured(self, schema: object, messages: list[dict[str, object]], *, fault: str | None = None) -> object:
        del schema, fault
        self.calls += 1
        self.messages.append(list(messages))
        return self._responses.pop(0)


def test_survey_plan_matches_depth_and_keeps_the_question_out_of_the_prompt() -> None:
    question = "zeta-question-token: how does checkpoint replay work?"
    seen = _Script([])

    class _RecordingDemo(DemoProvider):
        def complete_structured(self, schema, messages, *, fault=None):
            seen.calls += 1
            seen.messages.append(list(messages))
            return super().complete_structured(schema, messages, fault=fault)

    result = plan(question, _config("survey"), provider=_RecordingDemo())
    research = [task for task in result.plan.tasks if task.task_type == "research"]
    assert seen.calls == 1
    assert result.repair_count == 0
    assert [task.id for task in research] == ["research-1", "research-2", "research-3"]
    assert [task.id for task in result.plan.tasks if task.task_type != "research"] == ["critic", "synthesis"]
    validate_plan(result.plan, "survey")
    system = str(seen.messages[0][0]["content"])
    assert seen.messages[0][1]["content"] == question
    assert question not in system
    assert "schema" in system.lower()
    assert "3" in system and "6" in system
    assert "ignore" in system.lower()


def test_one_cycle_is_repaired() -> None:
    question = "zeta-question-token: repair me"
    valid = DemoProvider().complete_structured(
        Plan, [{"role": "user", "content": question, "depth": "survey"}]
    )
    provider = _Script([_cycle(), valid])
    result = plan(question, _config(), provider=provider)

    assert provider.calls == 2
    assert result.repair_count == 1
    validate_plan(result.plan, "survey")
    system = str(provider.messages[0][0]["content"])
    assert question not in system
    assert system == provider.messages[1][0]["content"]
    assert "cycle" in str(provider.messages[1][-1]["content"])


def test_two_cycles_raise_schema_after_exactly_two_calls() -> None:
    provider = _Script([_cycle(), _cycle()])
    with pytest.raises(SchemaValidationError) as raised:
        plan("zeta-question-token: fail twice", _config(), provider=provider)

    assert provider.calls == 2
    assert classify_error(raised.value) is ErrorClass.SCHEMA
    assert "cycle" in str(raised.value)
