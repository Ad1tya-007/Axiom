"""Dependency checks for a supervisor plan.

``validate_plan`` returns the plan with tasks in a stable topological order.
``ready`` tells the scheduler which of those tasks can start.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence

from app.domain.schemas import Plan, Task

DEPTH_RESEARCH_TASKS = {"survey": 3, "standard": 4, "deep": 6}
HUMAN_MIN_RESEARCH_TASKS = 1
HUMAN_MAX_RESEARCH_TASKS = 8


class InvalidPlan(ValueError):
    """The plan breaks a dependency, count, or role rule."""


def validate_plan(plan: Plan, depth: str) -> Plan:
    """Reject a plan that cannot be scheduled for this depth."""

    if depth not in DEPTH_RESEARCH_TASKS:
        raise InvalidPlan(f"unknown depth: {depth}")
    tasks = list(plan.tasks)
    _require_unique_ids(tasks)
    by_id = {task.id: task for task in tasks}
    _require_known_dependencies(tasks, by_id)
    _require_roles(tasks)
    research = [task for task in tasks if task.task_type == "research"]
    critics = [task for task in tasks if task.task_type == "critic"]
    syntheses = [task for task in tasks if task.task_type == "synthesis"]
    _require_research_dependencies(research, by_id)
    _require_critic_dependencies(critics, research)
    _require_synthesis_dependencies(syntheses, critics)
    expected = DEPTH_RESEARCH_TASKS[depth]
    # The supervisor fills a short sound plan. The count enforced here stays exact.
    if len(research) != expected:
        raise InvalidPlan(f"{depth} requires {expected} research tasks, found {len(research)}")
    return plan.model_copy(update={"tasks": _topological(tasks)})


def validate_human_plan(
    research_tasks: Sequence[Task],
    *,
    critic: Task,
    synthesis: Task,
) -> list[Task]:
    """Validate a human-edited research plan (1-8 research tasks) and re-wire critic/synthesis."""

    research = list(research_tasks)
    if not (HUMAN_MIN_RESEARCH_TASKS <= len(research) <= HUMAN_MAX_RESEARCH_TASKS):
        raise InvalidPlan(
            f"plan must keep between {HUMAN_MIN_RESEARCH_TASKS} and {HUMAN_MAX_RESEARCH_TASKS} research tasks"
        )
    rewired_critic = critic.model_copy(
        update={"dependencies": [task.id for task in research]}
    )
    rewired_synthesis = synthesis.model_copy(
        update={"dependencies": [rewired_critic.id]}
    )
    tasks = [*research, rewired_critic, rewired_synthesis]
    _require_unique_ids(tasks)
    by_id = {task.id: task for task in tasks}
    _require_known_dependencies(tasks, by_id)
    _require_roles(tasks)
    _require_research_dependencies(research, by_id)
    _require_critic_dependencies([rewired_critic], research)
    _require_synthesis_dependencies([rewired_synthesis], [rewired_critic])
    return _topological(tasks)


def ready(tasks: Sequence[Task], completed_ids: Iterable[str]) -> list[Task]:
    """Tasks whose dependencies are complete and which have not finished."""

    done = set(completed_ids)
    return [
        task
        for task in tasks
        if task.id not in done and set(task.dependencies) <= done
    ]


def _require_unique_ids(tasks: Sequence[Task]) -> None:
    seen: set[str] = set()
    for task in tasks:
        if task.id in seen:
            raise InvalidPlan(f"duplicate task id: {task.id}")
        seen.add(task.id)


def _require_known_dependencies(tasks: Sequence[Task], by_id: dict[str, Task]) -> None:
    for task in tasks:
        for dependency in task.dependencies:
            if dependency not in by_id:
                raise InvalidPlan(f"dependency {dependency} does not name a task")


def _require_roles(tasks: Sequence[Task]) -> None:
    expected = {"research": "researcher", "critic": "critic", "synthesis": "synthesizer"}
    for task in tasks:
        if task.task_type not in expected:
            raise InvalidPlan(f"unsupported task type: {task.task_type}")
        if task.assigned_role != expected[task.task_type]:
            raise InvalidPlan(
                f"task {task.id} with type {task.task_type} requires role {expected[task.task_type]}"
            )


def _require_research_dependencies(research: Sequence[Task], by_id: dict[str, Task]) -> None:
    for task in research:
        for dependency in task.dependencies:
            other = by_id[dependency]
            if other.task_type != "research":
                raise InvalidPlan(
                    f"research task {task.id} depends on {dependency}, not a research task"
                )


def _require_critic_dependencies(critics: Sequence[Task], research: Sequence[Task]) -> None:
    if len(critics) != 1:
        raise InvalidPlan("plan must contain exactly one critic")
    expected = {task.id for task in research}
    actual = set(critics[0].dependencies)
    if actual != expected:
        raise InvalidPlan("critic must depend on every research task and nothing else")


def _require_synthesis_dependencies(syntheses: Sequence[Task], critics: Sequence[Task]) -> None:
    if len(syntheses) != 1:
        raise InvalidPlan("plan must contain exactly one synthesis task")
    if set(syntheses[0].dependencies) != {critics[0].id}:
        raise InvalidPlan("synthesis must depend only on the critic")


def _topological(tasks: Sequence[Task]) -> list[Task]:
    by_id = {task.id: task for task in tasks}
    dependents: dict[str, list[str]] = {task.id: [] for task in tasks}
    indegree = {task.id: 0 for task in tasks}
    for task in tasks:
        for dependency in dict.fromkeys(task.dependencies):
            dependents[dependency].append(task.id)
            indegree[task.id] += 1
    index = {task.id: position for position, task in enumerate(tasks)}
    queue = deque(sorted((task.id for task in tasks if indegree[task.id] == 0), key=index.get))
    ordered: list[Task] = []
    while queue:
        current = queue.popleft()
        ordered.append(by_id[current])
        unlocked = []
        for child in dependents[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                unlocked.append(child)
        unlocked.sort(key=index.get)
        queue.extend(unlocked)
    if len(ordered) != len(tasks):
        raise InvalidPlan("plan contains a cycle")
    return ordered
