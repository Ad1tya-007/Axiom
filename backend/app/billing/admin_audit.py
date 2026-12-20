"""Admin-only billing telemetry, account listing, and webhook audit queries."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.entitlements import (
    active_quota_window,
    compute_effective_entitlements,
)
from app.billing.stripe_client import STRIPE_API_VERSION
from app.core.config import get_settings
from app.persistence.models import (
    BillingAccount,
    BillingCreditLedger,
    BillingUsagePeriod,
    StripeWebhookEvent,
    User,
)

PLAN_FREE = "free"
PLAN_PRO = "pro"
VALID_PLAN_TIERS = frozenset({PLAN_FREE, PLAN_PRO})
VALID_SUBSCRIPTION_STATUSES = frozenset(
    {
        "free",
        "active",
        "trialing",
        "past_due",
        "canceled",
        "unpaid",
        "incomplete",
        "incomplete_expired",
        "paused",
    }
)
VALID_WEBHOOK_STATUSES = frozenset({"processing", "processed", "ignored", "failed"})


@dataclass(frozen=True)
class BillingAccountFilters:
    plan_tier: str | None = None
    status: str | None = None
    query: str | None = None


@dataclass(frozen=True)
class WebhookEventFilters:
    status: str | None = None
    event_type: str | None = None
    query: str | None = None
    since_hours: int | None = None


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


async def get_billing_overview(session: AsyncSession) -> dict[str, Any]:
    """Compute aggregate billing metrics and non-secret configuration flags."""
    settings = get_settings()
    now = datetime.now(UTC)

    total_users = int(
        (await session.execute(select(func.count()).select_from(User))).scalar_one() or 0
    )

    plan_rows = (
        await session.execute(
            select(BillingAccount.plan_tier, func.count())
            .group_by(BillingAccount.plan_tier)
        )
    ).all()
    by_plan = {PLAN_FREE: 0, PLAN_PRO: 0}
    for tier, count in plan_rows:
        by_plan[str(tier)] = int(count)

    status_rows = (
        await session.execute(
            select(BillingAccount.subscription_status, func.count())
            .group_by(BillingAccount.subscription_status)
        )
    ).all()
    by_status: dict[str, int] = {str(status): int(count) for status, count in status_rows}

    totals_row = (
        await session.execute(
            select(
                func.count(BillingAccount.id),
                func.coalesce(func.sum(BillingAccount.credit_balance), 0),
                func.count().filter(BillingAccount.cancel_at_period_end.is_(True)),
                func.count().filter(BillingAccount.subscription_status == "past_due"),
            )
        )
    ).one()
    total_accounts = int(totals_row[0] or 0)
    outstanding_credits = int(totals_row[1] or 0)
    canceling_count = int(totals_row[2] or 0)
    past_due_count = int(totals_row[3] or 0)

    ledger_rows = (
        await session.execute(
            select(
                BillingCreditLedger.entry_type,
                func.coalesce(func.sum(BillingCreditLedger.delta), 0),
                func.count(BillingCreditLedger.id),
            ).group_by(BillingCreditLedger.entry_type)
        )
    ).all()
    credits_purchased = 0
    credits_consumed = 0
    credits_refunded = 0
    credits_admin_granted = 0
    credit_entries_count = 0
    for entry_type, delta_sum, row_count in ledger_rows:
        credit_entries_count += int(row_count)
        val = int(delta_sum or 0)
        if entry_type == "purchase":
            credits_purchased += val
        elif entry_type == "consume":
            credits_consumed += abs(val)
        elif entry_type == "refund":
            credits_refunded += abs(val)
        elif entry_type == "admin_grant":
            credits_admin_granted += val

    webhook_rows = (
        await session.execute(
            select(StripeWebhookEvent.status, func.count())
            .group_by(StripeWebhookEvent.status)
        )
    ).all()
    webhooks_by_status = {
        "processed": 0,
        "ignored": 0,
        "failed": 0,
        "processing": 0,
    }
    total_webhooks = 0
    for status, count in webhook_rows:
        c = int(count)
        total_webhooks += c
        webhooks_by_status[str(status)] = c

    failed_last_24h = int(
        (
            await session.execute(
                select(func.count())
                .select_from(StripeWebhookEvent)
                .where(
                    StripeWebhookEvent.status == "failed",
                    StripeWebhookEvent.received_at >= now - timedelta(hours=24),
                )
            )
        ).scalar_one()
        or 0
    )

    last_webhook_at = (
        await session.execute(select(func.max(StripeWebhookEvent.received_at)))
    ).scalar_one()

    return {
        "accounts": {
            "totalUsers": total_users,
            "totalAccounts": total_accounts,
            "byPlan": by_plan,
            "byStatus": by_status,
            "cancelingAtPeriodEnd": canceling_count,
            "pastDue": past_due_count,
        },
        "credits": {
            "outstandingBalance": outstanding_credits,
            "totalPurchased": credits_purchased,
            "totalConsumed": credits_consumed,
            "totalRefunded": credits_refunded,
            "totalAdminGranted": credits_admin_granted,
            "ledgerEntryCount": credit_entries_count,
        },
        "webhooks": {
            "total": total_webhooks,
            "byStatus": webhooks_by_status,
            "failedLast24h": failed_last_24h,
            "lastReceivedAt": _iso(last_webhook_at),
        },
        "config": {
            "billingEnabled": bool(settings.billing_enabled),
            "stripeApiVersion": STRIPE_API_VERSION,
            "stripeKeyConfigured": bool(
                settings.stripe_secret_key.get_secret_value().strip()
            ),
            "webhookSecretConfigured": bool(
                settings.stripe_webhook_secret.get_secret_value().strip()
            ),
            "proMonthlyConfigured": bool(settings.stripe_price_pro_monthly.strip()),
            "proAnnualConfigured": bool(settings.stripe_price_pro_annual.strip()),
            "packSmallConfigured": bool(settings.stripe_price_pack_small.strip()),
            "packLargeConfigured": bool(settings.stripe_price_pack_large.strip()),
            "freeMonthlyRunLimit": settings.billing_free_monthly_runs,
            "proMonthlyRunLimit": settings.billing_pro_monthly_runs,
            "pastDueGraceDays": settings.billing_past_due_grace_days,
        },
    }


async def query_billing_accounts(
    session: AsyncSession,
    *,
    filters: BillingAccountFilters,
    limit: int,
    before: tuple[datetime, uuid.UUID] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Return cursor-paginated billing accounts joined with user identity and active usage."""
    stmt = (
        select(BillingAccount, User)
        .join(User, User.id == BillingAccount.user_id)
    )
    conditions = []
    if filters.plan_tier:
        conditions.append(BillingAccount.plan_tier == filters.plan_tier)
    if filters.status:
        conditions.append(BillingAccount.subscription_status == filters.status)
    if filters.query:
        pattern = f"%{filters.query}%"
        conditions.append(
            or_(
                User.email.ilike(pattern),
                User.name.ilike(pattern),
                BillingAccount.stripe_customer_id.ilike(pattern),
                BillingAccount.stripe_subscription_id.ilike(pattern),
            )
        )
    if before is not None:
        cursor_ts, cursor_id = before
        conditions.append(
            or_(
                BillingAccount.updated_at < cursor_ts,
                and_(
                    BillingAccount.updated_at == cursor_ts,
                    BillingAccount.id < cursor_id,
                ),
            )
        )

    if conditions:
        stmt = stmt.where(*conditions)

    stmt = stmt.order_by(
        BillingAccount.updated_at.desc(),
        BillingAccount.id.desc(),
    ).limit(limit + 1)

    rows = list((await session.execute(stmt)).all())
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]

    now = datetime.now(UTC)
    settings = get_settings()
    presented: list[dict[str, Any]] = []
    for account, user in rows:
        ent = compute_effective_entitlements(account, user, settings, now=now)
        period_start, period_end = active_quota_window(account, ent, now=now)
        usage_row = (
            await session.execute(
                select(BillingUsagePeriod.runs_used).where(
                    BillingUsagePeriod.user_id == account.user_id,
                    BillingUsagePeriod.period_start == period_start,
                    BillingUsagePeriod.period_end == period_end,
                )
            )
        ).scalar_one_or_none()
        presented.append(
            {
                "id": str(account.id),
                "userId": str(account.user_id),
                "userEmail": user.email,
                "userName": user.name,
                "userRole": user.role,
                "planTier": account.plan_tier,
                "billingInterval": account.billing_interval,
                "subscriptionStatus": account.subscription_status,
                "cancelAtPeriodEnd": bool(account.cancel_at_period_end),
                "canceledAt": _iso(account.canceled_at),
                "paymentFailedAt": _iso(account.payment_failed_at),
                "currentPeriodStart": _iso(period_start),
                "currentPeriodEnd": _iso(period_end),
                "runsUsed": int(usage_row or 0),
                "runsLimit": None if ent.unlimited else ent.monthly_runs,
                "creditBalance": int(account.credit_balance),
                "stripeCustomerId": account.stripe_customer_id,
                "stripeSubscriptionId": account.stripe_subscription_id,
                "updatedAt": _iso(account.updated_at),
            }
        )

    return presented, has_more


async def query_webhook_events(
    session: AsyncSession,
    *,
    filters: WebhookEventFilters,
    limit: int,
    before: tuple[datetime, str] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Return cursor-paginated Stripe webhook audit events."""
    stmt = (
        select(StripeWebhookEvent, User.email)
        .outerjoin(User, User.id == StripeWebhookEvent.user_id)
    )
    conditions = []
    if filters.status:
        conditions.append(StripeWebhookEvent.status == filters.status)
    if filters.event_type:
        conditions.append(StripeWebhookEvent.event_type == filters.event_type)
    if filters.since_hours is not None:
        cutoff = datetime.now(UTC) - timedelta(hours=filters.since_hours)
        conditions.append(StripeWebhookEvent.received_at >= cutoff)
    if filters.query:
        pattern = f"%{filters.query}%"
        conditions.append(
            or_(
                StripeWebhookEvent.event_id.ilike(pattern),
                StripeWebhookEvent.event_type.ilike(pattern),
                StripeWebhookEvent.stripe_customer_id.ilike(pattern),
                StripeWebhookEvent.stripe_subscription_id.ilike(pattern),
                StripeWebhookEvent.error_summary.ilike(pattern),
                User.email.ilike(pattern),
            )
        )
    if before is not None:
        cursor_ts, cursor_event_id = before
        conditions.append(
            or_(
                StripeWebhookEvent.received_at < cursor_ts,
                and_(
                    StripeWebhookEvent.received_at == cursor_ts,
                    StripeWebhookEvent.event_id < cursor_event_id,
                ),
            )
        )

    if conditions:
        stmt = stmt.where(*conditions)

    stmt = stmt.order_by(
        StripeWebhookEvent.received_at.desc(),
        StripeWebhookEvent.event_id.desc(),
    ).limit(limit + 1)

    rows = list((await session.execute(stmt)).all())
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]

    presented = [
        {
            "eventId": event.event_id,
            "eventType": event.event_type,
            "apiVersion": event.api_version,
            "status": event.status,
            "stripeCreatedAt": _iso(event.stripe_created_at),
            "receivedAt": _iso(event.received_at),
            "processedAt": _iso(event.processed_at),
            "stripeCustomerId": event.stripe_customer_id,
            "stripeSubscriptionId": event.stripe_subscription_id,
            "userId": str(event.user_id) if event.user_id else None,
            "userEmail": email,
            "payloadSha256": event.payload_sha256,
            "errorSummary": event.error_summary,
        }
        for event, email in rows
    ]
    return presented, has_more
