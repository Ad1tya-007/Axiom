import pytest

from app.domain.graph_validation import InvalidPlan, ready, validate_human_plan, validate_plan
from app.domain.schemas import Plan, Task


def _task(task_id: str, task_type: str, dependencies: list[str] | None = None) -> Task:
    role = {"research": "researcher", "critic": "critic", "synthesis": "synthesizer"}
    return Task(
        id=task_id,
        task_type=task_type,
        title=task_id,
        question="What does the source say?",
        dependencies=dependencies or [],
        expected_evidence="a passage from the source",
        assigned_role=role[task_type],
    )


def _survey_chain() -> Plan:
    return Plan(
        tasks=[
            _task("research-1", "research"),
            _task("research-2", "research", ["research-1"]),
            _task("research-3", "research", ["research-2"]),
            _task("critic", "critic", ["research-1", "research-2", "research-3"]),
            _task("synthesis", "synthesis", ["critic"]),
        ]
    )


def test_survey_chain_of_three_research_tasks_is_valid() -> None:
    plan = validate_plan(_survey_chain(), "survey")
    assert [task.id for task in plan.tasks] == [
        "research-1",
        "research-2",
        "research-3",
        "critic",
        "synthesis",
    ]


def test_cycle_a_to_b_to_a_fails() -> None:
    plan = Plan(
        tasks=[
            _task("a", "research", ["b"]),
            _task("b", "research", ["a"]),
            _task("c", "research"),
            _task("critic", "critic", ["a", "b", "c"]),
            _task("synthesis", "synthesis", ["critic"]),
        ]
    )
    with pytest.raises(InvalidPlan, match="cycle"):
        validate_plan(plan, "survey")


def test_dependency_on_missing_fails() -> None:
    plan = _survey_chain()
    plan.tasks[1] = _task("research-2", "research", ["missing"])
    with pytest.raises(InvalidPlan, match="missing"):
        validate_plan(plan, "survey")


def test_duplicate_id_fails() -> None:
    plan = Plan(
        tasks=[
            _task("a", "research"),
            _task("a", "research"),
            _task("c", "research"),
            _task("critic", "critic", ["a", "c"]),
            _task("synthesis", "synthesis", ["critic"]),
        ]
    )
    with pytest.raises(InvalidPlan, match="duplicate task id: a"):
        validate_plan(plan, "survey")


def test_research_task_depending_on_critic_fails() -> None:
    plan = Plan(
        tasks=[
            _task("research-1", "research", ["critic"]),
            _task("research-2", "research"),
            _task("research-3", "research"),
            _task("critic", "critic", ["research-1", "research-2", "research-3"]),
            _task("synthesis", "synthesis", ["critic"]),
        ]
    )
    with pytest.raises(InvalidPlan, match="research task research-1 depends on critic"):
        validate_plan(plan, "survey")


def test_two_tasks_with_no_dependency_are_ready() -> None:
    tasks = [_task("a", "research"), _task("b", "research")]
    assert [task.id for task in ready(tasks, [])] == ["a", "b"]


def test_incomplete_dependency_is_not_ready() -> None:
    tasks = [_task("a", "research"), _task("b", "research", ["a"])]
    assert [task.id for task in ready(tasks, [])] == ["a"]
    assert [task.id for task in ready(tasks, ["a"])] == ["b"]


def test_planning_with_tasks_does_not_route_back_to_the_gate() -> None:
    """A PLANNING row that already has tasks must not keep the worker on the gate edge."""

    from types import SimpleNamespace

    from app.orchestration.graph import _phase

    done = SimpleNamespace(task_type="research", status="completed", id="research-1")
    assert _phase("PLANNING", []) == "plan"
    assert _phase("PLANNING", [done]) == "done"
    assert _phase("RUNNING", [done]) == "gate"


def test_standard_depth_rejects_three_research_tasks() -> None:
    with pytest.raises(InvalidPlan, match="standard requires 4 research tasks, found 3"):
        validate_plan(_survey_chain(), "standard")


def test_depth_cap_rejects_the_wrong_research_count() -> None:
    with pytest.raises(InvalidPlan, match="survey requires 3 research tasks, found 4"):
        validate_plan(
            Plan(
                tasks=[
                    _task("research-1", "research"),
                    _task("research-2", "research"),
                    _task("research-3", "research"),
                    _task("research-4", "research"),
                    _task("critic", "critic", ["research-1", "research-2", "research-3", "research-4"]),
                    _task("synthesis", "synthesis", ["critic"]),
                ]
            ),
            "survey",
        )


def test_validate_human_plan_allows_edits_drops_and_additions() -> None:
    base = _survey_chain().tasks
    critic = next(t for t in base if t.task_type == "critic")
    synthesis = next(t for t in base if t.task_type == "synthesis")
    edited = validate_human_plan(
        [
            _task("research-1", "research"),
            _task("research-4", "research"),
        ],
        critic=critic,
        synthesis=synthesis,
    )
    research = [t for t in edited if t.task_type == "research"]
    rewired_critic = next(t for t in edited if t.task_type == "critic")
    rewired_synthesis = next(t for t in edited if t.task_type == "synthesis")
    assert [t.id for t in research] == ["research-1", "research-4"]
    assert rewired_critic.dependencies == ["research-1", "research-4"]
    assert rewired_synthesis.dependencies == ["critic"]


def test_validate_human_plan_rejects_zero_or_too_many_tasks() -> None:
    base = _survey_chain().tasks
    critic = next(t for t in base if t.task_type == "critic")
    synthesis = next(t for t in base if t.task_type == "synthesis")
    with pytest.raises(InvalidPlan, match="between 1 and 8"):
        validate_human_plan([], critic=critic, synthesis=synthesis)
    too_many = [_task(f"research-{i}", "research") for i in range(1, 10)]
    with pytest.raises(InvalidPlan, match="between 1 and 8"):
        validate_human_plan(too_many, critic=critic, synthesis=synthesis)

