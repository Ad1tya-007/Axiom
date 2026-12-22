"""Start ready research tasks, up to three at a time."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.researcher import research_task
from app.domain.budgets import Budget, BudgetExhausted, ErrorClass
from app.domain.follow_up import parent_source_urls
from app.domain.schemas import domain_policy_from_config, parse_run_config
from app.evaluation.fault_injection import (
    configured_fault,
    database_interrupt_due,
)
from app.evaluation.runner import is_explicitly_simulated
from app.domain.state_machine import RunStatus
from app.persistence.models import ResearchRun, ResearchTask
from app.persistence.repositories import ResearchRepository, TransitionConflict
from app.observability.tracing import span
from app.tools.gateway import ToolError, ToolGateway, default_tools

LEASE = timedelta(seconds=60)
REFRESH_AFTER = timedelta(seconds=15)
CONCURRENCY = 3
Hook = Callable[[ResearchTask, list[ResearchTask]], Awaitable[None]]


def _clock() -> datetime:
    return datetime.now(timezone.utc)


async def research_pass(
    session: AsyncSession,
    *,
    run_id=None,
    on_claimed: Hook | None = None,
    concurrency: list[int] | None = None,
    now: Callable[[], datetime] | None = None,
) -> bool:
    """One scheduling pass. Return whether a research task was started."""

    clock = now or _clock
    repo = ResearchRepository(session)
    run = await _select_run(repo, run_id)
    if run is None:
        return False
    current_id = run.id
    await _release(session)
    await repo.promote_ready(current_id)
    tasks = await repo.list_tasks(current_id)
    await _release(session)
    moment = clock()
    claimable = [task for task in tasks if _claimable(task, moment)]
    if not claimable:
        return False
    fresh = [task for task in tasks if task.task_type == "research" and _lease_open(task, moment)]
    slots = CONCURRENCY - len(fresh)
    if slots <= 0:
        return False
    budget = _budget(run)
    try:
        budget.consume_iteration()
    except BudgetExhausted as exc:
        await repo.fail_run(current_id, RunStatus.RUNNING, run.version, str(exc))
        return False
    await repo.set_counters(current_id, iterations=budget.iterations, tool_calls=budget.tool_calls)
    started_tasks: list[ResearchTask] = []
    for task in claimable[:slots]:
        claimed = await repo.claim_research_task(current_id, task.id, now=clock(), lease=LEASE)
        if claimed is not None:
            started_tasks.append(claimed)
    if not started_tasks:
        return False
    latest = await repo.list_tasks(current_id)
    await _release(session)
    if concurrency is not None:
        concurrency.append(
            sum(1 for item in latest if item.task_type == "research" and item.status == "running")
        )
    if on_claimed is not None:
        for claimed in started_tasks:
            await on_claimed(claimed, latest)
    remaining_research = sum(
        1
        for item in latest
        if item.task_type == "research" and item.status not in {"completed", "failed"}
    )
    for index, claimed in enumerate(started_tasks):
        tasks_left = max(1, remaining_research - index)
        await _execute(
            session,
            repo,
            run,
            claimed,
            budget,
            clock,
            remaining_tasks=tasks_left,
        )
        await repo.set_counters(current_id, iterations=budget.iterations, tool_calls=budget.tool_calls)
        finished = await repo.get_task(current_id, claimed.id)
        if database_interrupt_due(
            str(current_id),
            claimed.id,
            configured_fault(dict(run.configuration)),
            finished is not None and finished.status == "completed",
        ):
            raise RuntimeError("asyncpg connection closed")
    return True


async def _execute(
    session: AsyncSession,
    repo: ResearchRepository,
    run: ResearchRun,
    task: ResearchTask,
    budget: Budget,
    clock: Callable[[], datetime],
    *,
    remaining_tasks: int = 1,
) -> None:
    override_demo = True if is_explicitly_simulated(dict(run.configuration)) else None
    allowed_domains, blocked_domains = domain_policy_from_config(dict(run.configuration))
    gateway = ToolGateway(
        session,
        budget,
        tools=default_tools(
            demo_mode=override_demo,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        ),
        now=clock,
        allowed_domains=allowed_domains,
        blocked_domains=blocked_domains,
    )
    current = await repo.get_task(run.id, task.id)
    await _release(session)
    if current is None or current.status != "running":
        return
    fresh_run = await repo.get_run(run.id)
    await _release(session)
    if fresh_run.status != RunStatus.RUNNING.value:
        return
    started = clock()
    claimed_attempt = task.attempt_count
    claimed_version = task.version

    async def refresh() -> None:
        nonlocal started
        if clock() - started >= REFRESH_AFTER:
            await repo.refresh_lease(
                run.id,
                task.id,
                now=clock(),
                lease=LEASE,
                expected_attempt=claimed_attempt,
                expected_version=claimed_version,
            )
            started = clock()

    try:
        with span(
            "agent.research",
            run_id=str(run.id),
            task_id=task.id,
            attempt_id=str(claimed_attempt),
        ):
            await research_task(
                gateway,
                repo,
                task,
                run_id=run.id,
                attempt=claimed_attempt,
                expected_version=claimed_version,
                refresh=refresh,
                demo_mode=override_demo,
                remaining_tasks=remaining_tasks,
                seed_used_urls=parent_source_urls(run.configuration),
            )
    except BudgetExhausted as exc:
        try:
            await repo.fail_task(
                run.id,
                task.id,
                {"class": ErrorClass.BUDGET.value, "message": str(exc)},
                expected_attempt=claimed_attempt,
                expected_version=claimed_version,
            )
        except TransitionConflict:
            return
        try:
            await repo.fail_run(run.id, RunStatus.RUNNING, run.version, str(exc))
        except TransitionConflict:
            return
    except ToolError as exc:
        try:
            await repo.fail_task(
                run.id,
                task.id,
                {"class": exc.error_class.value, "message": str(exc)},
                expected_attempt=claimed_attempt,
                expected_version=claimed_version,
            )
        except TransitionConflict:
            return
    except TransitionConflict:
        return


async def _release(session: AsyncSession) -> None:
    if session.in_transaction():
        await session.commit()


async def _select_run(repo: ResearchRepository, run_id) -> ResearchRun | None:
    if run_id is not None:
        run = await repo.get_run(run_id)
        if run.status != RunStatus.RUNNING.value:
            return None
        return run
    for run in await repo.list_by_status(RunStatus.RUNNING.value):
        tasks = await repo.list_tasks(run.id)
        if any(task.task_type == "research" and task.status not in {"completed", "failed"} for task in tasks):
            return run
    return None


def _budget(run: ResearchRun) -> Budget:
    config = parse_run_config(dict(run.configuration))
    started = run.started_at or _clock()
    budget = Budget.from_config(config, started_at=started)
    budget.tool_calls = run.tool_call_count
    budget.iterations = run.iteration_count
    return budget


def _lease_open(task: ResearchTask, now: datetime) -> bool:
    return task.status == "running" and task.lease_expires_at is not None and task.lease_expires_at > now


def _claimable(task: ResearchTask, now: datetime) -> bool:
    if task.task_type != "research":
        return False
    if task.status == "ready":
        return True
    return task.status == "running" and not _lease_open(task, now)
