import json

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
    user_msg = str(seen.messages[0][1]["content"])
    assert "<untrusted_question nonce=" in user_msg
    assert question in user_msg
    assert question not in system
    assert "schema" in system.lower()
    assert "3" in system and "6" in system
    assert "This run uses survey depth. Emit exactly 3 research tasks." in system
    assert "ignore" in system.lower()


def _parallel_plan(count: int, *, critic_dependencies: list[str] | None = None) -> Plan:
    research_ids = [f"research-{index}" for index in range(1, count + 1)]
    tasks = [_task(task_id, "research", "researcher", []) for task_id in research_ids]
    tasks.append(_task("critic", "critic", "critic", critic_dependencies or research_ids))
    tasks.append(_task("synthesis", "synthesis", "synthesizer", ["critic"]))
    return Plan(tasks=tasks)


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


def test_standard_plan_short_one_research_task_is_repaired() -> None:
    question = (
        "How effective is multi-agent collaboration compared to single-agent "
        "architectures for solving complex reasoning tasks, and what are the "
        "trade-offs in accuracy, cost, and latency?"
    )
    short = _parallel_plan(3)
    short.tasks[0] = short.tasks[0].model_copy(update={"question": "How does accuracy compare?"})
    short.tasks[1] = short.tasks[1].model_copy(update={"question": "How do cost and latency compare?"})
    short.tasks[2] = short.tasks[2].model_copy(
        update={"question": "When does a single agent stay ahead?", "dependencies": ["research-1"]}
    )
    provider = _Script([short])
    result = plan(question, _config("standard"), provider=provider)

    assert provider.calls == 1
    assert result.repair_count == 1
    validate_plan(result.plan, "standard")
    by_id = {task.id: task for task in result.plan.tasks}
    research = [task for task in result.plan.tasks if task.task_type == "research"]
    assert {task.id for task in research} == {"research-1", "research-2", "research-3", "research-4"}
    assert by_id["research-1"].question == "How does accuracy compare?"
    assert by_id["research-2"].question == "How do cost and latency compare?"
    assert by_id["research-3"].question == "When does a single agent stay ahead?"
    assert by_id["research-3"].dependencies == ["research-1"]
    assert question in by_id["research-4"].question
    assert by_id["research-4"].assigned_role == "researcher"
    assert set(by_id["critic"].dependencies) == {task.id for task in research}
    assert by_id["synthesis"].dependencies == ["critic"]
    position = {task.id: index for index, task in enumerate(result.plan.tasks)}
    for task in result.plan.tasks:
        for dependency in task.dependencies:
            assert position[dependency] < position[task.id]


def test_three_task_standard_plan_gains_one_critic_over_every_research_task() -> None:
    question = (
        "How effective is multi-agent collaboration compared to single-agent "
        "architectures for solving complex reasoning tasks, and what are the "
        "trade-offs in accuracy, cost, and latency?"
    )
    raw = json.dumps(
        {
            "tasks": [
                _research_payload("research-1", "How does accuracy compare?", []),
                _research_payload(
                    "research-2",
                    "How do cost and latency compare?",
                    ["research-1"],
                ),
                _research_payload(
                    "research-3",
                    "When does a single agent stay ahead?",
                    ["research-1"],
                ),
            ]
        }
    )
    provider = _Script([raw])
    result = plan(question, _config("standard"), provider=provider)

    assert provider.calls == 1
    assert result.repair_count == 1
    validate_plan(result.plan, "standard")
    by_id = {task.id: task for task in result.plan.tasks}
    research = [task for task in result.plan.tasks if task.task_type == "research"]
    critics = [task for task in result.plan.tasks if task.task_type == "critic"]
    syntheses = [task for task in result.plan.tasks if task.task_type == "synthesis"]
    assert {task.id for task in research} == {
        "research-1",
        "research-2",
        "research-3",
        "research-4",
    }
    assert len(critics) == 1
    assert set(critics[0].dependencies) == {task.id for task in research}
    assert len(syntheses) == 1
    assert syntheses[0].dependencies == ["critic"]
    assert by_id["research-1"].question == "How does accuracy compare?"
    assert by_id["research-2"].question == "How do cost and latency compare?"
    assert by_id["research-3"].question == "When does a single agent stay ahead?"
    assert by_id["research-3"].dependencies == ["research-1"]
    assert question in by_id["research-4"].question
    assert by_id["research-4"].assigned_role == "researcher"
    position = {task.id: index for index, task in enumerate(result.plan.tasks)}
    for task in result.plan.tasks:
        for dependency in task.dependencies:
            assert position[dependency] < position[task.id]


def test_missing_critic_repoints_a_synthesis_that_depended_on_research() -> None:
    raw = json.dumps(
        {
            "tasks": [
                _research_payload("research-1", "How does accuracy compare?", []),
                _research_payload("research-2", "How do cost and latency compare?", []),
                _research_payload("research-3", "When does a single agent stay ahead?", []),
                {
                    "id": "synthesis",
                    "task_type": "synthesis",
                    "title": "Write the report",
                    "question": "What should the report say?",
                    "expected_evidence": "a cited report",
                    "assigned_role": "synthesizer",
                    "dependencies": ["research-1"],
                },
            ]
        }
    )
    provider = _Script([raw])
    result = plan("zeta-question-token: synthesis followed research", _config("standard"), provider=provider)

    assert provider.calls == 1
    assert result.repair_count == 1
    validate_plan(result.plan, "standard")
    research = [task for task in result.plan.tasks if task.task_type == "research"]
    critics = [task for task in result.plan.tasks if task.task_type == "critic"]
    synthesis = next(task for task in result.plan.tasks if task.task_type == "synthesis")
    assert len(research) == 4
    assert len(critics) == 1
    assert set(critics[0].dependencies) == {task.id for task in research}
    assert synthesis.dependencies == ["critic"]
    assert synthesis.question == "What should the report say?"


def _research_payload(task_id: str, question: str, dependencies: list[str]) -> dict[str, object]:
    return {
        "id": task_id,
        "task_type": "research",
        "title": task_id,
        "question": question,
        "expected_evidence": "a cited source",
        "assigned_role": "researcher",
        "dependencies": dependencies,
    }


def test_demo_standard_plan_is_accepted_without_repair() -> None:
    result = plan(
        "zeta-question-token: standard depth stays exact",
        _config("standard"),
        provider=DemoProvider(),
    )
    research = [task for task in result.plan.tasks if task.task_type == "research"]
    assert result.repair_count == 0
    assert [task.id for task in research] == ["research-1", "research-2", "research-3", "research-4"]
    validate_plan(result.plan, "standard")


def test_seed_sources_do_not_replace_the_demo_plan_question() -> None:
    config = RunConfig(
        depth="survey",
        sources="mixed",
        budget="standard",
        seedUrls=["https://example.org/docs/checkpoint-replay"],
        seedDocuments=[
            {
                "id": "abcdef123456",
                "filename": "notes.md",
                "mediaType": "text/markdown",
                "charCount": 24,
                "text": "Uploaded WAL notes.",
            }
        ],
    )
    result = plan(
        "How does Postgres replay a WAL record after a crash?",
        config,
        provider=DemoProvider(),
    )
    research = [task for task in result.plan.tasks if task.task_type == "research"]
    assert research
    assert all("WAL record" in task.question for task in research)
    assert all("untrusted_seed_sources" not in task.question for task in research)


def test_short_standard_plan_with_a_bad_critic_still_fails() -> None:
    bad = _parallel_plan(3, critic_dependencies=["research-1", "research-2"])
    provider = _Script([bad, bad])
    with pytest.raises(SchemaValidationError, match="critic must depend on every research task"):
        plan("zeta-question-token: bad critic", _config("standard"), provider=provider)
    assert provider.calls == 2


def test_short_plan_with_two_critics_still_fails() -> None:
    payload = _parallel_plan(3).model_dump()
    duplicate = dict(payload["tasks"][-2])
    duplicate["id"] = "critic-2"
    duplicate["dependencies"] = ["research-1"]
    payload["tasks"].append(duplicate)
    raw = json.dumps(payload)
    provider = _Script([raw, raw])
    with pytest.raises(SchemaValidationError, match="exactly one critic") as raised:
        plan("zeta-question-token: two critics", _config("standard"), provider=provider)
    assert provider.calls == 2
    assert "input_value" not in str(raised.value)
    assert "tasks" not in str(raised.value)


def test_survey_plan_with_an_extra_research_task_still_fails() -> None:
    extra = _parallel_plan(4)
    provider = _Script([extra, extra])
    with pytest.raises(SchemaValidationError, match="survey requires 3 research tasks, found 4"):
        plan("zeta-question-token: too many", _config("survey"), provider=provider)
    assert provider.calls == 2


def test_two_cycles_raise_schema_after_exactly_two_calls() -> None:
    provider = _Script([_cycle(), _cycle()])
    with pytest.raises(SchemaValidationError) as raised:
        plan("zeta-question-token: fail twice", _config(), provider=provider)

    assert provider.calls == 2
    assert classify_error(raised.value) is ErrorClass.SCHEMA
    assert "cycle" in str(raised.value)
