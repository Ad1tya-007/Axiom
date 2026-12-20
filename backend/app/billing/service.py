"""Billing orchestration: customer lifecycle, Checkout, Portal, sync, credit ledger, and refunds."""

from __future__ import annotations

import logging
import math
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.billing.entitlements import (
    PAID_ACTIVE_STATUSES,
    active_quota_window,
    compute_effective_entitlements,
)
from app.billing.plans import (
    TopUpPackSpec,
    match_pack_by_code,
    match_pack_by_price_id,
    match_subscription_price,
    resolve_pack_spec,
    resolve_subscription_price,
)
from app.billing.stripe_client import BillingStripeGateway, StripeGatewayError
from app.core.config import Settings
from app.core.logging import setup_logging
from app.persistence.models import (
    BillingAccount,
    BillingCreditLedger,
    BillingUsagePeriod,
    User,
)

_LOGGER = logging.getLogger("axiom.billing")

_VALID_SUBSCRIPTION_STATUSES = frozenset(
    {
        "free",
        "trialing",
        "active",
        "past_due",
        "canceled",
        "unpaid",
        "incomplete",
        "incomplete_expired",
        "paused",
    }
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _from_unix(ts: Any) -> datetime | None:
    if isinstance(ts, (int, float)) and ts > 0:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc)
    return None


def _parse_uuid(raw: Any) -> uuid.UUID | None:
    if isinstance(raw, uuid.UUID):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return uuid.UUID(raw.strip())
        except ValueError:
            return None
    return None


def _extract_id(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, dict):
        raw = value.get("id")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _extract_subscription_fields(sub: dict[str, Any]) -> dict[str, Any]:
    """Normalize Stripe Subscription fields across both 2025+/2026 (item-level periods) and classic schemas."""

    items_data = ((sub.get("items") or {}).get("data") or [])
    first_item = items_data[0] if isinstance(items_data, list) and items_data else {}
    price_obj = first_item.get("price") if isinstance(first_item, dict) else {}
    if not isinstance(price_obj, dict):
        price_obj = {}

    price_id = price_obj.get("id") if isinstance(price_obj.get("id"), str) else None
    recurring = price_obj.get("recurring") if isinstance(price_obj.get("recurring"), dict) else {}
    raw_interval = recurring.get("interval") if isinstance(recurring.get("interval"), str) else None
    interval = raw_interval if raw_interval in {"month", "year"} else None

    period_start = _from_unix(
        first_item.get("current_period_start")
        if isinstance(first_item, dict) and first_item.get("current_period_start")
        else sub.get("current_period_start")
    )
    period_end = _from_unix(
        first_item.get("current_period_end")
        if isinstance(first_item, dict) and first_item.get("current_period_end")
        else sub.get("current_period_end")
    )

    raw_status = str(sub.get("status") or "free").strip().lower()
    status = raw_status if raw_status in _VALID_SUBSCRIPTION_STATUSES else "free"

    metadata = sub.get("metadata") if isinstance(sub.get("metadata"), dict) else {}
    return {
        "subscription_id": _extract_id(sub.get("id")),
        "customer_id": _extract_id(sub.get("customer")),
        "status": status,
        "price_id": price_id,
        "interval": interval,
        "current_period_start": period_start,
        "current_period_end": period_end,
        "cancel_at_period_end": bool(sub.get("cancel_at_period_end", False)),
        "canceled_at": _from_unix(sub.get("canceled_at")),
        "metadata_user_id": _parse_uuid(metadata.get("axiom_user_id")),
    }


async def ensure_billing_account(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> BillingAccount:
    now = _now()
    await session.execute(
        pg_insert(BillingAccount)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            plan_tier="free",
            subscription_status="free",
            cancel_at_period_end=False,
            credit_balance=0,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[BillingAccount.user_id])
    )
    stmt = select(BillingAccount).where(BillingAccount.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    account = await session.scalar(stmt)
    assert account is not None
    return account


async def get_billing_summary(
    session: AsyncSession,
    *,
    user: User,
    settings: Settings,
    now: datetime | None = None,
) -> dict[str, object]:
    current_time = now if now is not None else _now()
    account = await session.scalar(
        select(BillingAccount).where(BillingAccount.user_id == user.id)
    )
    entitlements = compute_effective_entitlements(account, user, settings, current_time)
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

    if entitlements.unlimited:
        remaining_included: int | None = None
        total_available: int | None = None
    else:
        limit = entitlements.monthly_runs or 0
        remaining_included = max(0, limit - runs_used)
        total_available = remaining_included + credit_balance

    return {
        "billingEnabled": settings.billing_enabled,
        "planTier": entitlements.plan_tier,
        "effectiveTier": entitlements.effective_tier,
        "billingInterval": account.billing_interval if account is not None else None,
        "subscriptionStatus": entitlements.subscription_status,
        "cancelAtPeriodEnd": bool(account.cancel_at_period_end) if account is not None else False,
        "canceledAt": (
            account.canceled_at.isoformat()
            if account is not None and account.canceled_at is not None
            else None
        ),
        "currentPeriodStart": period_start.isoformat(),
        "currentPeriodEnd": period_end.isoformat(),
        "paymentFailedAt": (
            account.payment_failed_at.isoformat()
            if account is not None and account.payment_failed_at is not None
            else None
        ),
        "pastDueGraceActive": entitlements.past_due_grace_active,
        "pastDueBlocked": entitlements.past_due_blocked,
        "graceEndsAt": (
            entitlements.grace_ends_at.isoformat()
            if entitlements.grace_ends_at is not None
            else None
        ),
        "canManageBilling": bool(
            account is not None
            and account.stripe_customer_id
            and settings.stripe_api_configured
        ),
        "usage": {
            "runsUsed": runs_used,
            "runsLimit": entitlements.monthly_runs,
            "remainingIncluded": remaining_included,
            "creditBalance": credit_balance,
            "totalAvailable": total_available,
            "unlimited": entitlements.unlimited,
            "periodStart": period_start.isoformat(),
            "periodEnd": period_end.isoformat(),
        },
        "entitlements": {
            "allowedModels": list(entitlements.allowed_models),
            "allowedBudgets": list(entitlements.allowed_budgets),
            "allowedDepths": list(entitlements.allowed_depths),
        },
    }


async def _ensure_stripe_customer_id(
    session: AsyncSession,
    *,
    user: User,
    gateway: BillingStripeGateway,
) -> tuple[BillingAccount, str]:
    """Lazily create and persist a 1:1 Stripe Customer under row lock with idempotency key."""

    if session.in_transaction():
        await session.commit()

    async with session.begin():
        account = await ensure_billing_account(session, user.id, for_update=True)
        if account.stripe_customer_id:
            return account, account.stripe_customer_id

        try:
            customer = await gateway.create_customer(
                email=user.email,
                name=user.name,
                user_id=str(user.id),
                idempotency_key=f"axiom-cust-{user.id}",
            )
        except StripeGatewayError as exc:
            raise ApiError(
                502,
                "stripe_error",
                "Unable to initialize billing profile with Stripe. Please try again.",
            ) from exc

        customer_id = _extract_id(customer.get("id"))
        if not customer_id:
            raise ApiError(502, "stripe_error", "Stripe returned an invalid customer response.")
        account.stripe_customer_id = customer_id
        account.updated_at = _now()
        return account, customer_id


async def create_checkout(
    session: AsyncSession,
    *,
    user: User,
    kind: str,
    plan: str | None,
    interval: str | None,
    pack_code: str | None,
    client_idempotency_key: str | None,
    settings: Settings,
    gateway: BillingStripeGateway,
) -> dict[str, object]:
    """Create a Stripe Hosted Checkout session for either Pro subscription or a top-up pack."""

    if not settings.stripe_api_configured:
        raise ApiError(
            503,
            "billing_not_configured",
            "Stripe billing is not configured on this server.",
        )

    account, customer_id = await _ensure_stripe_customer_id(
        session, user=user, gateway=gateway
    )

    public_base = settings.app_public_url.rstrip("/")
    success_url = f"{public_base}/settings?billing=success&session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{public_base}/settings?billing=canceled"

    nonce = (
        client_idempotency_key.strip()[:80]
        if client_idempotency_key and client_idempotency_key.strip()
        else str(int(time.time() // 15))
    )

    if kind == "subscription":
        if (
            account.plan_tier == "pro"
            and account.subscription_status in PAID_ACTIVE_STATUSES
            and account.stripe_subscription_id
        ):
            raise ApiError(
                409,
                "already_subscribed",
                "You already have an active Pro subscription. Open the Billing Portal to change intervals or manage your plan.",
                details={"portalPath": "/settings?section=billing"},
            )
        chosen_plan = plan or "pro"
        chosen_interval = interval or "month"
        price_id = resolve_subscription_price(chosen_plan, chosen_interval, settings)
        params: dict[str, Any] = {
            "mode": "subscription",
            "customer": customer_id,
            "client_reference_id": str(user.id),
            "line_items": [{"price": price_id, "quantity": 1}],
            "success_url": success_url,
            "cancel_url": cancel_url,
            "allow_promotion_codes": True,
            "billing_address_collection": "auto",
            "customer_update": {"address": "auto", "name": "auto"},
            "metadata": {
                "axiom_user_id": str(user.id),
                "kind": "subscription",
                "plan": chosen_plan,
                "interval": chosen_interval,
            },
            "subscription_data": {
                "metadata": {
                    "axiom_user_id": str(user.id),
                    "plan": chosen_plan,
                    "interval": chosen_interval,
                }
            },
        }
        if settings.stripe_automatic_tax:
            params["automatic_tax"] = {"enabled": True}
        idem_key = f"axiom-chk-sub-{user.id}-{price_id}-{nonce}"
    elif kind == "pack":
        if not pack_code:
            raise ApiError(422, "validation_error", "packCode is required for top-up checkout.")
        pack = resolve_pack_spec(pack_code, settings)
        params = {
            "mode": "payment",
            "customer": customer_id,
            "client_reference_id": str(user.id),
            "line_items": [{"price": pack.stripe_price_id, "quantity": 1}],
            "success_url": success_url,
            "cancel_url": cancel_url,
            "allow_promotion_codes": True,
            "billing_address_collection": "auto",
            "customer_update": {"address": "auto", "name": "auto"},
            "invoice_creation": {"enabled": True},
            "metadata": {
                "axiom_user_id": str(user.id),
                "kind": "pack",
                "pack_code": pack.code,
                "credits": str(pack.runs),
            },
            "payment_intent_data": {
                "metadata": {
                    "axiom_user_id": str(user.id),
                    "kind": "pack",
                    "pack_code": pack.code,
                    "credits": str(pack.runs),
                }
            },
        }
        if settings.stripe_automatic_tax:
            params["automatic_tax"] = {"enabled": True}
        idem_key = f"axiom-chk-pack-{user.id}-{pack.code}-{nonce}"
    else:
        raise ApiError(
            422,
            "validation_error",
            f"Unsupported checkout kind {kind!r}. Use 'subscription' or 'pack'.",
        )

    try:
        checkout_session = await gateway.create_checkout_session(
            params=params,
            idempotency_key=idem_key,
        )
    except StripeGatewayError as exc:
        raise ApiError(
            502,
            "stripe_error",
            "Unable to start Stripe Checkout right now. Please try again.",
        ) from exc

    url = checkout_session.get("url")
    session_id = _extract_id(checkout_session.get("id"))
    if not isinstance(url, str) or not url or not session_id:
        raise ApiError(502, "stripe_error", "Stripe Checkout did not return a valid session URL.")

    return {"url": url, "sessionId": session_id}


async def create_portal(
    session: AsyncSession,
    *,
    user: User,
    settings: Settings,
    gateway: BillingStripeGateway,
) -> dict[str, object]:
    if not settings.stripe_api_configured:
        raise ApiError(
            503,
            "billing_not_configured",
            "Stripe billing is not configured on this server.",
        )

    account = await session.scalar(
        select(BillingAccount).where(BillingAccount.user_id == user.id)
    )
    if account is None or not account.stripe_customer_id:
        raise ApiError(
            400,
            "no_billing_customer",
            "No Stripe billing profile exists for this account yet. Upgrade or purchase a run pack first.",
        )

    return_url = f"{settings.app_public_url.rstrip('/')}/settings?billing=portal_return"
    idem_key = f"axiom-portal-{user.id}-{int(time.time() // 10)}"
    try:
        portal = await gateway.create_portal_session(
            customer_id=account.stripe_customer_id,
            return_url=return_url,
            configuration_id=settings.stripe_portal_configuration_id or None,
            idempotency_key=idem_key,
        )
    except StripeGatewayError as exc:
        raise ApiError(
            502,
            "stripe_error",
            "Unable to open the Stripe Billing Portal right now. Please try again.",
        ) from exc

    url = portal.get("url")
    if not isinstance(url, str) or not url:
        raise ApiError(502, "stripe_error", "Stripe Billing Portal did not return a valid URL.")
    return {"url": url}


def _resolve_pack_from_checkout_session(
    checkout_session: dict[str, Any],
    settings: Settings,
) -> TopUpPackSpec | None:
    metadata = checkout_session.get("metadata")
    if isinstance(metadata, dict):
        pack = match_pack_by_code(
            str(metadata.get("pack_code") or "").strip() or None,
            settings,
        )
        if pack is not None:
            return pack

    line_items = (checkout_session.get("line_items") or {}).get("data") or []
    if isinstance(line_items, list):
        for item in line_items:
            if not isinstance(item, dict):
                continue
            price = item.get("price")
            price_id = price.get("id") if isinstance(price, dict) else None
            pack = match_pack_by_price_id(price_id, settings)
            if pack is not None:
                return pack
    return None


async def grant_topup_credits_idempotent(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    pack_code: str,
    credits: int,
    checkout_session_id: str | None,
    payment_intent_id: str | None,
    stripe_event_id: str | None,
    customer_id: str | None = None,
) -> bool:
    """Grant purchased top-up credits at most once across webhooks and checkout/sync.

    Returns True when credits were newly granted, False when already credited.
    """

    if credits <= 0:
        return False

    if session.in_transaction():
        await session.commit()

    now = _now()
    async with session.begin():
        account = await ensure_billing_account(session, user_id, for_update=True)
        if customer_id and not account.stripe_customer_id:
            account.stripe_customer_id = customer_id

        # Check existing purchase ledger entries before insert so both partial unique indexes
        # (checkout_session_id AND payment_intent_id) are respected without aborting the TX.
        if checkout_session_id:
            existing_cs = await session.scalar(
                select(BillingCreditLedger.id).where(
                    BillingCreditLedger.stripe_checkout_session_id == checkout_session_id,
                    BillingCreditLedger.entry_type == "purchase",
                )
            )
            if existing_cs is not None:
                return False

        if payment_intent_id:
            existing_pi = await session.scalar(
                select(BillingCreditLedger.id).where(
                    BillingCreditLedger.stripe_payment_intent_id == payment_intent_id,
                    BillingCreditLedger.entry_type == "purchase",
                )
            )
            if existing_pi is not None:
                return False

        new_balance = account.credit_balance + credits
        insert_stmt = pg_insert(BillingCreditLedger).values(
            id=uuid.uuid4(),
            user_id=user_id,
            entry_type="purchase",
            delta=credits,
            balance_after=new_balance,
            pack_code=pack_code,
            run_id=None,
            stripe_checkout_session_id=checkout_session_id,
            stripe_payment_intent_id=payment_intent_id,
            stripe_charge_id=None,
            stripe_event_id=stripe_event_id,
            note=f"Purchased {pack_code} ({credits} run credits).",
            created_at=now,
        )
        if checkout_session_id:
            insert_stmt = insert_stmt.on_conflict_do_nothing(
                index_elements=[
                    BillingCreditLedger.stripe_checkout_session_id,
                    BillingCreditLedger.entry_type,
                ],
                index_where=BillingCreditLedger.stripe_checkout_session_id.is_not(None),
            )
        result = await session.execute(insert_stmt.returning(BillingCreditLedger.id))
        inserted_id = result.scalar_one_or_none()
        if inserted_id is None:
            return False

        account.credit_balance = new_balance
        account.updated_at = now
        return True


async def reverse_refunded_credits_idempotent(
    session: AsyncSession,
    *,
    charge_obj: dict[str, Any],
    stripe_event_id: str | None,
) -> int:
    """Safely reverse top-up credits on charge.refunded, clamping so balance never goes negative.

    Returns the number of credits deducted (0 if non-pack charge, already reversed, or balance is 0).
    """

    charge_id = _extract_id(charge_obj.get("id"))
    payment_intent_id = _extract_id(charge_obj.get("payment_intent"))
    if not payment_intent_id:
        return 0

    amount = int(charge_obj.get("amount") or 0)
    amount_refunded = int(charge_obj.get("amount_refunded") or 0)
    if amount <= 0 or amount_refunded <= 0:
        return 0

    if session.in_transaction():
        await session.commit()

    now = _now()
    async with session.begin():
        purchase = await session.scalar(
            select(BillingCreditLedger).where(
                BillingCreditLedger.stripe_payment_intent_id == payment_intent_id,
                BillingCreditLedger.entry_type == "purchase",
            )
        )
        if purchase is None or purchase.delta <= 0:
            return 0

        if charge_id and stripe_event_id:
            existing_refund = await session.scalar(
                select(BillingCreditLedger.id).where(
                    BillingCreditLedger.stripe_charge_id == charge_id,
                    BillingCreditLedger.stripe_event_id == stripe_event_id,
                    BillingCreditLedger.entry_type == "refund",
                )
            )
            if existing_refund is not None:
                return 0

        account = await ensure_billing_account(session, purchase.user_id, for_update=True)

        already_reversed = abs(
            int(
                (
                    await session.scalar(
                        select(func.coalesce(func.sum(BillingCreditLedger.delta), 0)).where(
                            BillingCreditLedger.stripe_payment_intent_id == payment_intent_id,
                            BillingCreditLedger.entry_type == "refund",
                        )
                    )
                )
                or 0
            )
        )

        # Full refund reverses all purchased credits; partial refund scales proportionally.
        if amount_refunded >= amount:
            target_total_reversed = purchase.delta
        else:
            target_total_reversed = min(
                purchase.delta,
                math.ceil((purchase.delta * amount_refunded) / amount),
            )

        incremental_to_reverse = max(0, target_total_reversed - already_reversed)
        if incremental_to_reverse <= 0:
            return 0

        # Clamp strictly to current credit_balance so balance never drops below 0.
        deduct = min(incremental_to_reverse, account.credit_balance)
        new_balance = account.credit_balance - deduct

        session.add(
            BillingCreditLedger(
                id=uuid.uuid4(),
                user_id=purchase.user_id,
                entry_type="refund",
                delta=-deduct,
                balance_after=new_balance,
                pack_code=purchase.pack_code,
                run_id=None,
                stripe_checkout_session_id=None,
                stripe_payment_intent_id=payment_intent_id,
                stripe_charge_id=charge_id,
                stripe_event_id=stripe_event_id,
                note=(
                    f"Refunded {deduct} top-up credits"
                    + (
                        f" (clamped from {incremental_to_reverse} at zero balance)."
                        if deduct < incremental_to_reverse
                        else "."
                    )
                ),
                created_at=now,
            )
        )
        account.credit_balance = new_balance
        account.updated_at = now
        return deduct


async def sync_subscription_to_account(
    session: AsyncSession,
    subscription_obj: dict[str, Any],
    settings: Settings,
    *,
    user_id_hint: uuid.UUID | None = None,
    event_created: int | None = None,
    force_payment_failed_at: datetime | None = None,
    clear_payment_failed: bool = False,
) -> BillingAccount | None:
    """Idempotently reconcile a Stripe Subscription onto billing_accounts."""

    fields = _extract_subscription_fields(subscription_obj)
    sub_id = fields["subscription_id"]
    customer_id = fields["customer_id"]

    if session.in_transaction():
        await session.commit()

    now = _now()
    async with session.begin():
        account: BillingAccount | None = None
        target_user_id = user_id_hint or fields["metadata_user_id"]

        if target_user_id is not None:
            # Verify user exists before creating a billing_account row.
            user_exists = await session.scalar(
                select(User.id).where(User.id == target_user_id)
            )
            if user_exists is not None:
                account = await ensure_billing_account(
                    session, target_user_id, for_update=True
                )

        if account is None and customer_id:
            account = await session.scalar(
                select(BillingAccount)
                .where(BillingAccount.stripe_customer_id == customer_id)
                .with_for_update()
            )

        if account is None and sub_id:
            account = await session.scalar(
                select(BillingAccount)
                .where(BillingAccount.stripe_subscription_id == sub_id)
                .with_for_update()
            )

        if account is None:
            return None

        # Guard against out-of-order stale webhook snapshots.
        if (
            event_created is not None
            and account.last_stripe_event_created is not None
            and event_created < account.last_stripe_event_created
        ):
            return account

        status = fields["status"]
        # Never let a delayed deletion/cancellation of an older subscription clobber a newer active one.
        if (
            sub_id
            and account.stripe_subscription_id
            and sub_id != account.stripe_subscription_id
            and account.subscription_status in PAID_ACTIVE_STATUSES
            and status in {"canceled", "incomplete_expired", "unpaid"}
        ):
            return account

        if customer_id and not account.stripe_customer_id:
            account.stripe_customer_id = customer_id

        price_id = fields["price_id"]
        matched = match_subscription_price(price_id, settings)
        inferred_interval = matched[1] if matched is not None else fields["interval"]

        if status in {"active", "trialing", "past_due"}:
            account.plan_tier = matched[0] if matched is not None else "pro"
            account.billing_interval = inferred_interval
            account.stripe_subscription_id = sub_id or account.stripe_subscription_id
            account.stripe_price_id = price_id or account.stripe_price_id
        else:
            account.plan_tier = "free"
            account.billing_interval = None
            account.stripe_price_id = price_id
            if status in {"canceled", "incomplete_expired"}:
                account.stripe_subscription_id = sub_id or account.stripe_subscription_id

        account.subscription_status = status
        if fields["current_period_start"] is not None:
            account.current_period_start = fields["current_period_start"]
        if fields["current_period_end"] is not None:
            account.current_period_end = fields["current_period_end"]
        account.cancel_at_period_end = fields["cancel_at_period_end"]
        account.canceled_at = fields["canceled_at"]

        if clear_payment_failed or status in {"active", "trialing", "free", "canceled"}:
            account.payment_failed_at = None
        elif force_payment_failed_at is not None:
            if account.payment_failed_at is None:
                account.payment_failed_at = force_payment_failed_at
        elif status == "past_due" and account.payment_failed_at is None:
            account.payment_failed_at = now

        if event_created is not None:
            account.last_stripe_event_created = max(
                event_created, account.last_stripe_event_created or 0
            )
        account.updated_at = now

        # Pre-seed the active usage period window on active Pro renewal so reads are instant.
        if (
            account.plan_tier == "pro"
            and status in PAID_ACTIVE_STATUSES
            and account.current_period_start is not None
            and account.current_period_end is not None
            and account.current_period_end > account.current_period_start
        ):
            await session.execute(
                pg_insert(BillingUsagePeriod)
                .values(
                    id=uuid.uuid4(),
                    user_id=account.user_id,
                    period_start=account.current_period_start,
                    period_end=account.current_period_end,
                    runs_used=0,
                    updated_at=now,
                )
                .on_conflict_do_nothing(
                    constraint="uq_billing_usage_periods_user_window"
                )
            )

        return account


async def unlink_deleted_customer(
    session: AsyncSession,
    *,
    customer_id: str,
    event_created: int | None = None,
) -> BillingAccount | None:
    if session.in_transaction():
        await session.commit()

    now = _now()
    async with session.begin():
        account = await session.scalar(
            select(BillingAccount)
            .where(BillingAccount.stripe_customer_id == customer_id)
            .with_for_update()
        )
        if account is None:
            return None
        if (
            event_created is not None
            and account.last_stripe_event_created is not None
            and event_created < account.last_stripe_event_created
        ):
            return account
        account.stripe_customer_id = None
        account.stripe_subscription_id = None
        account.stripe_price_id = None
        account.plan_tier = "free"
        account.billing_interval = None
        account.subscription_status = "free"
        account.cancel_at_period_end = False
        account.payment_failed_at = None
        if event_created is not None:
            account.last_stripe_event_created = max(
                event_created, account.last_stripe_event_created or 0
            )
        account.updated_at = now
        return account


async def sync_checkout_session(
    session: AsyncSession,
    *,
    user: User,
    session_id: str,
    settings: Settings,
    gateway: BillingStripeGateway,
) -> dict[str, object]:
    """Reconcile a completed Checkout Session on browser return (eliminates webhook lag)."""

    if not settings.stripe_api_configured:
        raise ApiError(
            503,
            "billing_not_configured",
            "Stripe billing is not configured on this server.",
        )

    cleaned_id = session_id.strip()
    if not cleaned_id.startswith("cs_") or len(cleaned_id) > 128:
        raise ApiError(422, "validation_error", "sessionId must be a valid Stripe Checkout session ID.")

    try:
        checkout_session = await gateway.retrieve_checkout_session(cleaned_id)
    except StripeGatewayError as exc:
        raise ApiError(
            502,
            "stripe_error",
            "Unable to verify Checkout session with Stripe right now.",
        ) from exc

    account = await session.scalar(
        select(BillingAccount).where(BillingAccount.user_id == user.id)
    )
    customer_id = _extract_id(checkout_session.get("customer"))
    client_ref = _parse_uuid(checkout_session.get("client_reference_id"))
    metadata = checkout_session.get("metadata") if isinstance(checkout_session.get("metadata"), dict) else {}
    meta_user_id = _parse_uuid(metadata.get("axiom_user_id"))

    owns_by_customer = (
        account is not None
        and account.stripe_customer_id is not None
        and customer_id == account.stripe_customer_id
    )
    owns_by_user = client_ref == user.id or meta_user_id == user.id

    if not (owns_by_customer or owns_by_user):
        raise ApiError(404, "not_found", "Checkout session not found.")

    mode = str(checkout_session.get("mode") or "").lower()
    payment_status = str(checkout_session.get("payment_status") or "").lower()
    synced = False
    credits_granted = 0

    if mode == "subscription" and payment_status in {"paid", "no_payment_required"}:
        sub_value = checkout_session.get("subscription")
        sub_dict: dict[str, Any] | None = None
        if isinstance(sub_value, dict):
            sub_dict = sub_value
        elif isinstance(sub_value, str) and sub_value:
            try:
                sub_dict = await gateway.retrieve_subscription(sub_value)
            except StripeGatewayError as exc:
                raise ApiError(
                    502,
                    "stripe_error",
                    "Unable to fetch subscription details from Stripe.",
                ) from exc
        if sub_dict is not None:
            await sync_subscription_to_account(
                session,
                sub_dict,
                settings,
                user_id_hint=user.id,
                clear_payment_failed=True,
            )
            synced = True
    elif mode == "payment" and payment_status == "paid":
        pack = _resolve_pack_from_checkout_session(checkout_session, settings)
        if pack is not None:
            pi_id = _extract_id(checkout_session.get("payment_intent"))
            granted = await grant_topup_credits_idempotent(
                session,
                user_id=user.id,
                pack_code=pack.code,
                credits=pack.runs,
                checkout_session_id=cleaned_id,
                payment_intent_id=pi_id,
                stripe_event_id=None,
                customer_id=customer_id,
            )
            synced = True
            credits_granted = pack.runs if granted else 0

    setup_logging()
    _LOGGER.info(
        "billing.checkout_sync",
        extra={
            "fields": {
                "event": "billing.checkout_sync",
                "user_id": str(user.id),
                "mode": mode,
                "synced": synced,
                "credits_granted": credits_granted,
            }
        },
    )

    summary = await get_billing_summary(session, user=user, settings=settings)
    return {
        "synced": synced,
        "mode": mode,
        "creditsGranted": credits_granted,
        "summary": summary,
    }
