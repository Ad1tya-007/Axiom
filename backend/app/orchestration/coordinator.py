"""Planning section. The worker claims CREATED runs and stores one plan."""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.supervisor import plan
from app.domain.budgets import SchemaValidationError
from app.domain.graph_validation import InvalidPlan
from app.domain.schemas import RunConfig
from app.domain.state_machine import RunStatus
from app.persistence.repositories import ResearchRepository


async def plan_once(session: AsyncSession, *, provider: object | None = None) -> bool:
    """Claim one CREATED run and plan it. Return whether a run was claimed."""

    repo = ResearchRepository(session)
    run = await repo.claim_next_created()
    if run is None:
        return False
    await plan_claimed(session, run.id, run.version, run.question, dict(run.configuration), provider=provider)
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
    try:
        config = RunConfig.model_validate(configuration)
        planned = plan(question, config, provider=provider)
    except (SchemaValidationError, InvalidPlan, ValidationError) as exc:
        await repo.fail_run(run_id, RunStatus.PLANNING, version, str(exc))
        return
    await repo.store_plan(run_id, version, list(planned.plan.tasks))
