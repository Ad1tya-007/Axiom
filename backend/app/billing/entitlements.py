"""Plan entitlements, quota window calculation, pre-flight checks, and atomic run reservation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.billing.plans import (
    ALL_DEPTHS,
    FREE_ALLOWED_BUDGETS,
    FREE_ALLOWED_MODELS,
    PRO_ALLOWED_BUDGETS,
    PRO_ALLOWED_MODELS,
)
from app.core.config import Settings
from app.domain.schemas import RunConfig
from app.domain.state_machine import RunStatus, frontend_status
from app.persistence.models import (
    BillingAccount,
    BillingCreditLedger,
    BillingUsageEvent,
    BillingUsagePeriod,
    ResearchRun,
    User,
)

PAID_ACTIVE_STATUSES = frozenset({"active", "trialing"})


@dataclass(frozen=True)
class EffectiveEntitlements:
    plan_tier: str
    effective_tier: str
    subscription_status: str
    monthly_runs: int | None
    allowed_models: tuple[str, ...]
    allowed_budgets: tuple[str, ...]
    allowed_depths: tuple[str, ...]
    unlimited: bool
    past_due_grace_active: bool
    past_due_blocked: bool
    grace_ends_at: datetime | None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def utc_calendar_month_window(now: datetime) -> tuple[datetime, datetime]:
    utc_now = now.astimezone(timezone.utc)
    start = datetime(utc_now.year, utc_now.month, 1, tzinfo=timezone.utc)
    if utc_now.month == 12:
        end = datetime(utc_now.year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(utc_now.year, utc_now.month + 1, 1, tzinfo=timezone.utc)
    return start, end


def compute_effective_entitlements(
    account: BillingAccount | None,
    user: User,
    settings: Settings,
    now: datetime | None = None,
) -> EffectiveEntitlements:
    """Derive effective plan, quotas, model/budget gates, and past_due grace standing."""

    current_time = now if now is not None else _now()

    if not settings.billing_enabled or user.role == "admin":
        stored_tier = account.plan_tier if account is not None else "free"
        stored_status = account.subscription_status if account is not None else "free"
        return EffectiveEntitlements(
            plan_tier=stored_tier,
            effective_tier="admin" if user.role == "admin" else "unlimited",
            subscription_status=stored_status,
            monthly_runs=None,
            allowed_models=PRO_ALLOWED_MODELS,
            allowed_budgets=PRO_ALLOWED_BUDGETS,
            allowed_depths=ALL_DEPTHS,
            unlimited=True,
            past_due_grace_active=False,
            past_due_blocked=False,
            grace_ends_at=None,
        )

    plan_tier = account.plan_tier if account is not None else "free"
    sub_status = account.subscription_status if account is not None else "free"

    if plan_tier == "pro" and sub_status in PAID_ACTIVE_STATUSES:
        return EffectiveEntitlements(
            plan_tier="pro",
            effective_tier="pro",
            subscription_status=sub_status,
            monthly_runs=settings.billing_pro_monthly_runs,
            allowed_models=PRO_ALLOWED_MODELS,
            allowed_budgets=PRO_ALLOWED_BUDGETS,
            allowed_depths=ALL_DEPTHS,
            unlimited=False,
            past_due_grace_active=False,
            past_due_blocked=False,
            grace_ends_at=None,
        )

    if plan_tier == "pro" and sub_status == "past_due":
        failed_at = account.payment_failed_at if account is not None else None
        grace_days = settings.billing_past_due_grace_days
        grace_ends_at = (
            failed_at + timedelta(days=grace_days) if failed_at is not None else None
        )
        within_grace = (
            grace_days > 0
            and (grace_ends_at is None or current_time < grace_ends_at)
        )
        if within_grace:
            return EffectiveEntitlements(
                plan_tier="pro",
                effective_tier="pro",
                subscription_status="past_due",
                monthly_runs=settings.billing_pro_monthly_runs,
                allowed_models=PRO_ALLOWED_MODELS,
                allowed_budgets=PRO_ALLOWED_BUDGETS,
                allowed_depths=ALL_DEPTHS,
                unlimited=False,
                past_due_grace_active=True,
                past_due_blocked=False,
                grace_ends_at=grace_ends_at,
            )
        return EffectiveEntitlements(
            plan_tier="pro",
            effective_tier="free",
            subscription_status="past_due",
            monthly_runs=settings.billing_free_monthly_runs,
            allowed_models=FREE_ALLOWED_MODELS,
            allowed_budgets=FREE_ALLOWED_BUDGETS,
            allowed_depths=ALL_DEPTHS,
            unlimited=False,
            past_due_grace_active=False,
            past_due_blocked=True,
            grace_ends_at=grace_ends_at,
        )

    return EffectiveEntitlements(
        plan_tier="free",
        effective_tier="free",
        subscription_status=sub_status if sub_status != "active" else "free",
        monthly_runs=settings.billing_free_monthly_runs,
        allowed_models=FREE_ALLOWED_MODELS,
        allowed_budgets=FREE_ALLOWED_BUDGETS,
        allowed_depths=ALL_DEPTHS,
        unlimited=False,
        past_due_grace_active=False,
        past_due_blocked=False,
        grace_ends_at=None,
    )


def active_quota_window(
    account: BillingAccount | None,
    entitlements: EffectiveEntitlements,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Return [period_start, period_end) anchored to Stripe for Pro or UTC month for Free."""

    current_time = now if now is not None else _now()
    if (
        entitlements.effective_tier == "pro"
        and account is not None
        and account.current_period_start is not None
        and account.current_period_end is not None
        and account.current_period_end > account.current_period_start
    ):
        return account.current_period_start, account.current_period_end
    return utc_calendar_month_window(current_time)


def _assert_plan_features(
    *,
    config: RunConfig,
    entitlements: EffectiveEntitlements,
    runs_used: int,
    credit_balance: int,
    period_end: datetime,
) -> None:
    if entitlements.past_due_blocked:
        raise ApiError(
            402,
            "payment_past_due",
            "Your Pro subscription payment is past due. Update your payment method in Billing Settings to continue starting runs.",
            details={
                "plan": entitlements.plan_tier,
                "runsUsed": runs_used,
                "runsLimit": entitlements.monthly_runs,
                "creditBalance": credit_balance,
                "periodEnd": period_end.isoformat(),
                "requiredPlan": "pro",
                "upgradePath": "/settings?section=billing",
            },
        )

    chosen_model = config.model or "gpt-4o-mini"
    if chosen_model not in entitlements.allowed_models:
        raise ApiError(
            402,
            "plan_feature_required",
            f"Model {chosen_model} requires the Pro plan. Upgrade to Pro or choose gpt-4o-mini / gpt-4.1-mini.",
            details={
                "plan": entitlements.plan_tier,
                "feature": "model",
                "requested": chosen_model,
                "runsUsed": runs_used,
                "runsLimit": entitlements.monthly_runs,
                "creditBalance": credit_balance,
                "periodEnd": period_end.isoformat(),
                "requiredPlan": "pro",
                "upgradePath": "/pricing",
            },
        )

    if config.budget not in entitlements.allowed_budgets:
        raise ApiError(
            402,
            "plan_feature_required",
            f"The {config.budget} tool-call budget requires the Pro plan. Upgrade to Pro or select tight / standard budget.",
            details={
                "plan": entitlements.plan_tier,
                "feature": "budget",
                "requested": config.budget,
                "runsUsed": runs_used,
                "runsLimit": entitlements.monthly_runs,
                "creditBalance": credit_balance,
                "periodEnd": period_end.isoformat(),
                "requiredPlan": "pro",
                "upgradePath": "/pricing",
            },
        )


def _raise_quota_exceeded(
    *,
    entitlements: EffectiveEntitlements,
    runs_used: int,
    credit_balance: int,
    period_end: datetime,
) -> None:
    plan_label = "Pro" if entitlements.effective_tier == "pro" else "Free"
    limit = entitlements.monthly_runs or 0
    if entitlements.effective_tier == "pro":
        message = (
            f"You have used all {limit} included Pro runs for this billing period and have no top-up credits left. "
            "Buy a top-up run pack in Settings or Pricing to continue immediately."
        )
    else:
        message = (
            f"You have used all {limit} Free research runs for this month and have no top-up credits left. "
            "Upgrade to Pro or buy a top-up run pack to continue."
        )
    raise ApiError(
        402,
        "quota_exceeded",
        message,
        details={
            "plan": entitlements.plan_tier,
            "runsUsed": runs_used,
            "runsLimit": limit,
            "creditBalance": credit_balance,
            "periodEnd": period_end.isoformat(),
            "requiredPlan": "pro" if plan_label == "Free" else "pack",
            "upgradePath": "/pricing",
        },
    )


async def check_run_entitlement_preflight(
    session: AsyncSession,
    *,
    user: User,
    config: RunConfig,
    settings: Settings,
    now: datetime | None = None,
) -> None:
    """Cheap read-only entitlement check run between Layer 1 and Layer 2 guardrails.

    Prevents over-quota users or requests for locked models/budgets from spending
    Layer 2 OpenAI classifier tokens, without mutating any billing counters.
    """

    if not settings.billing_enabled or user.role == "admin":
        return

    current_time = now if now is not None else _now()
    account = await session.scalar(
        select(BillingAccount).where(BillingAccount.user_id == user.id)
    )
    entitlements = compute_effective_entitlements(account, user, settings, current_time)
    if entitlements.unlimited:
        return

    period_start, period_end = active_quota_window(account, entitlements, current_time)
    usage_row = await session.scalar(
        select(BillingUsagePeriod).where(
            BillingUsagePeriod.user_id == user.id,
            BillingUsagePeriod.period_start == period_start,
            BillingUsagePeriod.period_end == period_end,
        )
    )
    runs_used = usage_row.runs_used if usage_row is not None else 0
    credit_balance = account.credit_balance if account is not None else 0

    _assert_plan_features(
        config=config,
        entitlements=entitlements,
        runs_used=runs_used,
        credit_balance=credit_balance,
        period_end=period_end,
    )

    limit = entitlements.monthly_runs or 0
    if runs_used >= limit and credit_balance <= 0:
        _raise_quota_exceeded(
            entitlements=entitlements,
            runs_used=runs_used,
            credit_balance=credit_balance,
            period_end=period_end,
        )


async def create_run_with_entitlement(
    session: AsyncSession,
    *,
    user: User,
    question: str,
    config: RunConfig,
    configuration: dict[str, object],
    llm_model: str | None,
    settings: Settings,
    parent_run_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> ResearchRun:
    """Atomically reserve included quota or top-up credit and insert ResearchRun in one TX.

    Called only AFTER Layer 1 and Layer 2 prompt guardrails approve the prompt.
    Uses ``SELECT ... FOR UPDATE`` on ``billing_accounts`` to serialize concurrent
    ``POST /api/runs`` requests for the same user.
    """

    current_time = now if now is not None else _now()
    chosen_model = llm_model
    if chosen_model is None and isinstance(configuration.get("model"), str):
        candidate = str(configuration["model"]).strip()
        chosen_model = candidate or None

    run = ResearchRun(
        id=uuid.uuid4(),
        user_id=user.id,
        parent_run_id=parent_run_id,
        question=question,
        status=RunStatus.CREATED.value,
        configuration=configuration,
        llm_model=chosen_model,
        schema_version=1,
        created_at=current_time,
        updated_at=current_time,
        current_phase=frontend_status(RunStatus.CREATED).phase,
        iteration_count=0,
        tool_call_count=0,
        version=1,
    )

    if not settings.billing_enabled or user.role == "admin":
        if session.in_transaction():
            await session.commit()
        async with session.begin():
            session.add(run)
        from app.observability.tracing import emit

        emit("run.create", run_id=str(run.id))
        return run

    # Ensure any implicit read transaction from preflight is closed before starting the atomic TX.
    if session.in_transaction():
        await session.commit()

    async with session.begin():
        await session.execute(
            pg_insert(BillingAccount)
            .values(
                id=uuid.uuid4(),
                user_id=user.id,
                plan_tier="free",
                subscription_status="free",
                cancel_at_period_end=False,
                credit_balance=0,
                created_at=current_time,
                updated_at=current_time,
            )
            .on_conflict_do_nothing(index_elements=[BillingAccount.user_id])
        )
        account = await session.scalar(
            select(BillingAccount)
            .where(BillingAccount.user_id == user.id)
            .with_for_update()
        )
        assert account is not None

        entitlements = compute_effective_entitlements(account, user, settings, current_time)
        period_start, period_end = active_quota_window(account, entitlements, current_time)

        await session.execute(
            pg_insert(BillingUsagePeriod)
            .values(
                id=uuid.uuid4(),
                user_id=user.id,
                period_start=period_start,
                period_end=period_end,
                runs_used=0,
                updated_at=current_time,
            )
            .on_conflict_do_nothing(
                constraint="uq_billing_usage_periods_user_window"
            )
        )
        usage_row = await session.scalar(
            select(BillingUsagePeriod)
            .where(
                BillingUsagePeriod.user_id == user.id,
                BillingUsagePeriod.period_start == period_start,
                BillingUsagePeriod.period_end == period_end,
            )
            .with_for_update()
        )
        assert usage_row is not None

        _assert_plan_features(
            config=config,
            entitlements=entitlements,
            runs_used=usage_row.runs_used,
            credit_balance=account.credit_balance,
            period_end=period_end,
        )

        limit = entitlements.monthly_runs or 0
        if usage_row.runs_used < limit:
            usage_row.runs_used += 1
            usage_row.updated_at = current_time
            usage_source = "run_included"
        elif account.credit_balance > 0:
            account.credit_balance -= 1
            account.updated_at = current_time
            usage_source = "run_credit"
        else:
            _raise_quota_exceeded(
                entitlements=entitlements,
                runs_used=usage_row.runs_used,
                credit_balance=account.credit_balance,
                period_end=period_end,
            )

        session.add(run)
        await session.flush()

        session.add(
            BillingUsageEvent(
                id=uuid.uuid4(),
                user_id=user.id,
                run_id=run.id,
                event_type=usage_source,
                delta=1,
                period_start=period_start,
                created_at=current_time,
            )
        )
        if usage_source == "run_credit":
            session.add(
                BillingCreditLedger(
                    id=uuid.uuid4(),
                    user_id=user.id,
                    entry_type="consume",
                    delta=-1,
                    balance_after=account.credit_balance,
                    pack_code=None,
                    run_id=run.id,
                    note="Consumed 1 top-up run credit for research run.",
                    created_at=current_time,
                )
            )

    from app.observability.tracing import emit

    emit("run.create", run_id=str(run.id))
    return run
