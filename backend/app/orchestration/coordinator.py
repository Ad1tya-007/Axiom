"""Planning, then the research loop. The API does not run either inline."""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.providers.demo import DemoProvider
from app.agents.supervisor import PromptInjectionRefusal, plan
from app.domain.budgets import SchemaValidationError
from app.domain.follow_up import extract_follow_up_context
from app.domain.graph_validation import InvalidPlan
from app.domain.schemas import parse_run_config
from app.evaluation.cost import capture_usage
from app.evaluation.fault_injection import bind_fault, reset_fault, configured_fault
from app.evaluation.runner import is_explicitly_simulated
from app.domain.state_machine import RunStatus
from app.observability.tracing import emit
from app.orchestration.scheduler import research_pass
from app.persistence.repositories import ResearchRepository


async def plan_once(session: AsyncSession, *, provider: object | None = None) -> bool:
    """Claim one CREATED run and plan it. Return whether a run was claimed."""

    repo = ResearchRepository(session)
    run = await repo.claim_next_created()
    if run is None:
        return False
    configuration = dict(run.configuration)
    if run.llm_model and "model" not in configuration:
        configuration["model"] = run.llm_model
    await plan_claimed(session, run.id, run.version, run.question, configuration, provider=provider)
    return True


async def plan_claimed(
    session: AsyncSession,
    run_id,
    version: int,
    question: str,
    configuration: dict[str, object],
    *,
    provider: object | None = None,
) -> None:
    repo = ResearchRepository(session)
    token = bind_fault(str(run_id), configured_fault(configuration))
    selected_provider = (
        provider
        if provider is not None
        else (DemoProvider() if is_explicitly_simulated(configuration) else None)
    )
    try:
        try:
            config = parse_run_config(configuration)
            raw_feedback = configuration.get("planFeedback")
            feedback = str(raw_feedback).strip() if isinstance(raw_feedback, str) else None
            follow_up_context = extract_follow_up_context(configuration)
            with capture_usage() as usage:
                planned = plan(
                    question,
                    config,
                    provider=selected_provider,
                    run_id=str(run_id),
                    plan_feedback=feedback or None,
                    follow_up_context=follow_up_context,
                )
        except PromptInjectionRefusal:
            emit("run.guard_blocked", run_id=str(run_id), status="error", error_class="permanent")
            await repo.fail_run(
                run_id,
                RunStatus.PLANNING,
                version,
                "Run stopped: prompt violated research safety policy.",
            )
            return
        except (SchemaValidationError, InvalidPlan, ValidationError) as exc:
            await repo.fail_run(run_id, RunStatus.PLANNING, version, str(exc))
            return
        if usage.total_tokens > 0:
            await repo.add_usage(run_id, tokens=usage.total_tokens, cost_estimate=usage.cost_usd)
        await repo.store_plan(run_id, version, list(planned.plan.tasks))
    finally:
        reset_fault(token)


async def approval_gate(session: AsyncSession) -> bool:
    """Move one finished run to WAITING_APPROVAL. Does not synthesize."""

    repo = ResearchRepository(session)
    runs = await repo.list_by_status(RunStatus.RUNNING.value)
    if session.in_transaction():
        await session.commit()
    for run in runs:
        opened = await repo.submit_for_approval(run.id)
        if opened is not None:
            return True
    return False


async def run_research(session: AsyncSession, run_id, **kwargs: object) -> None:
    """Keep scheduling until this run has no ready research work.

    Only a RUNNING run is scheduled. Pause and cancel stop the loop.
    Completed tasks are not claimed again.
    """

    while await research_pass(session, run_id=run_id, **kwargs):
        pass
