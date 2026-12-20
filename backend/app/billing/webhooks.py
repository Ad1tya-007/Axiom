"""Signed, idempotent Stripe webhook processor with canonical state reconciliation."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import match_pack_by_code, match_pack_by_price_id
from app.billing.service import (
    _extract_id,
    _from_unix,
    _parse_uuid,
    grant_topup_credits_idempotent,
    reverse_refunded_credits_idempotent,
    sync_subscription_to_account,
    unlink_deleted_customer,
)
from app.billing.stripe_client import (
    BillingStripeGateway,
    StripeGatewayError,
    verify_webhook_signature,
)
from app.core.config import Settings
from app.core.logging import sanitize_error_message, setup_logging
from app.persistence.models import BillingAccount, StripeWebhookEvent

_LOGGER = logging.getLogger("axiom.billing.webhook")

HANDLED_EVENT_TYPES = frozenset(
    {
        "checkout.session.completed",
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.paid",
        "invoice.payment_failed",
        "charge.refunded",
        "customer.deleted",
    }
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event_correlation(event_type: str, data_obj: dict[str, Any]) -> tuple[str | None, str | None, uuid.UUID | None]:
    customer_id = _extract_id(data_obj.get("customer"))
    sub_id = _extract_id(data_obj.get("subscription"))
    if event_type.startswith("customer.subscription."):
        sub_id = _extract_id(data_obj.get("id")) or sub_id
    elif event_type == "customer.deleted":
        customer_id = _extract_id(data_obj.get("id")) or customer_id
    elif event_type.startswith("invoice."):
        parent = data_obj.get("parent")
        if isinstance(parent, dict):
            sub_details = parent.get("subscription_details")
            if isinstance(sub_details, dict):
                sub_id = _extract_id(sub_details.get("subscription")) or sub_id

    metadata = data_obj.get("metadata") if isinstance(data_obj.get("metadata"), dict) else {}
    user_id = _parse_uuid(data_obj.get("client_reference_id")) or _parse_uuid(
        metadata.get("axiom_user_id")
    )
    return customer_id, sub_id, user_id


async def _claim_webhook_event(
    session: AsyncSession,
    *,
    event_id: str,
    event_type: str,
    api_version: str | None,
    stripe_created_at: datetime,
    customer_id: str | None,
    subscription_id: str | None,
    user_id: uuid.UUID | None,
    payload_sha256: str,
) -> str:
    """Atomically claim an event for processing.

    Returns ``"claimed"``, ``"duplicate"``, or ``"in_flight"``.
    Previously ``failed`` events are atomically reclaimed so Stripe retries succeed.
    """

    if session.in_transaction():
        await session.commit()

    now = _now()
    async with session.begin():
        inserted = await session.execute(
            pg_insert(StripeWebhookEvent)
            .values(
                event_id=event_id,
                event_type=event_type,
                api_version=api_version,
                stripe_created_at=stripe_created_at,
                status="processing",
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                user_id=user_id,
                payload_sha256=payload_sha256,
                error_summary=None,
                received_at=now,
                processed_at=None,
            )
            .on_conflict_do_nothing(index_elements=[StripeWebhookEvent.event_id])
            .returning(StripeWebhookEvent.event_id)
        )
        if inserted.scalar_one_or_none() is not None:
            return "claimed"

        existing = await session.scalar(
            select(StripeWebhookEvent)
            .where(StripeWebhookEvent.event_id == event_id)
            .with_for_update()
        )
        if existing is None:
            return "duplicate"
        if existing.status in {"processed", "ignored"}:
            return "duplicate"
        if existing.status == "failed":
            existing.status = "processing"
            existing.error_summary = None
            existing.processed_at = None
            return "claimed"
        return "in_flight"


async def _mark_webhook_status(
    session: AsyncSession,
    *,
    event_id: str,
    status: str,
    user_id: uuid.UUID | None = None,
    customer_id: str | None = None,
    subscription_id: str | None = None,
    error_summary: str | None = None,
) -> None:
    if session.in_transaction():
        await session.commit()

    now = _now()
    values: dict[str, Any] = {
        "status": status,
        "processed_at": now if status in {"processed", "ignored"} else None,
        "error_summary": sanitize_error_message(error_summary) if error_summary else None,
    }
    if user_id is not None:
        values["user_id"] = user_id
    if customer_id is not None:
        values["stripe_customer_id"] = customer_id
    if subscription_id is not None:
        values["stripe_subscription_id"] = subscription_id

    async with session.begin():
        await session.execute(
            update(StripeWebhookEvent)
            .where(StripeWebhookEvent.event_id == event_id)
            .values(**values)
        )


async def _resolve_user_id_for_customer(
    session: AsyncSession,
    customer_id: str | None,
) -> uuid.UUID | None:
    if not customer_id:
        return None
    return await session.scalar(
        select(BillingAccount.user_id).where(BillingAccount.stripe_customer_id == customer_id)
    )


async def _fetch_canonical_subscription(
    sub_id: str | None,
    fallback_obj: dict[str, Any] | None,
    gateway: BillingStripeGateway | None,
) -> dict[str, Any] | None:
    """Reconcile canonical subscription state from Stripe when a gateway is available."""

    if sub_id and gateway is not None:
        try:
            return await gateway.retrieve_subscription(sub_id)
        except StripeGatewayError as exc:
            if exc.retryable:
                raise
            # Non-retryable 404/deleted falls back to the webhook snapshot if present.
    return fallback_obj


async def process_stripe_webhook(
    session: AsyncSession,
    *,
    raw_body: bytes,
    sig_header: str | None,
    settings: Settings,
    gateway: BillingStripeGateway | None = None,
) -> dict[str, object]:
    """Verify, deduplicate, and process one Stripe webhook event."""

    event = verify_webhook_signature(
        raw_body=raw_body,
        sig_header=sig_header,
        webhook_secret=settings.stripe_webhook_secret.get_secret_value(),
    )

    event_id = str(event.get("id") or "").strip()
    event_type = str(event.get("type") or "").strip()
    api_version = event.get("api_version") if isinstance(event.get("api_version"), str) else None
    event_created_int = int(event.get("created") or 0)
    stripe_created_at = _from_unix(event_created_int) or _now()
    data_obj = (event.get("data") or {}).get("object")
    if not isinstance(data_obj, dict):
        data_obj = {}

    if not event_id or not event_type:
        return {"received": True, "status": "ignored"}

    payload_sha256 = hashlib.sha256(raw_body).hexdigest()
    customer_id, sub_id, user_id = _event_correlation(event_type, data_obj)

    claim = await _claim_webhook_event(
        session,
        event_id=event_id,
        event_type=event_type,
        api_version=api_version,
        stripe_created_at=stripe_created_at,
        customer_id=customer_id,
        subscription_id=sub_id,
        user_id=user_id,
        payload_sha256=payload_sha256,
    )
    if claim == "duplicate":
        return {"received": True, "duplicate": True, "eventId": event_id}
    if claim == "in_flight":
        return {"received": True, "duplicate": True, "inFlight": True, "eventId": event_id}

    if event_type not in HANDLED_EVENT_TYPES:
        await _mark_webhook_status(session, event_id=event_id, status="ignored")
        return {"received": True, "status": "ignored", "eventId": event_id}

    resolved_user_id = user_id
    try:
        if event_type == "checkout.session.completed":
            resolved_user_id = await _handle_checkout_completed(
                session,
                data_obj=data_obj,
                event_id=event_id,
                event_created=event_created_int,
                customer_id=customer_id,
                sub_id=sub_id,
                user_id=user_id,
                settings=settings,
                gateway=gateway,
            )
        elif event_type in {
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        }:
            canonical = await _fetch_canonical_subscription(
                sub_id=sub_id,
                fallback_obj=data_obj,
                gateway=gateway,
            )
            if canonical is not None:
                account = await sync_subscription_to_account(
                    session,
                    canonical,
                    settings,
                    user_id_hint=user_id,
                    event_created=event_created_int,
                )
                if account is not None:
                    resolved_user_id = account.user_id
        elif event_type == "invoice.paid":
            canonical = await _fetch_canonical_subscription(
                sub_id=sub_id,
                fallback_obj=None,
                gateway=gateway,
            )
            if canonical is not None:
                account = await sync_subscription_to_account(
                    session,
                    canonical,
                    settings,
                    user_id_hint=user_id,
                    event_created=event_created_int,
                    clear_payment_failed=True,
                )
                if account is not None:
                    resolved_user_id = account.user_id
            elif customer_id:
                resolved_user_id = await _resolve_user_id_for_customer(session, customer_id)
        elif event_type == "invoice.payment_failed":
            canonical = await _fetch_canonical_subscription(
                sub_id=sub_id,
                fallback_obj=(
                    {
                        "id": sub_id,
                        "customer": customer_id,
                        "status": "past_due",
                    }
                    if sub_id or customer_id
                    else None
                ),
                gateway=gateway,
            )
            if canonical is not None:
                # Ensure payment_failed_at is recorded even if Stripe hasn't flipped status yet.
                if canonical.get("status") not in {"past_due", "unpaid", "canceled"}:
                    canonical = {**canonical, "status": "past_due"}
                account = await sync_subscription_to_account(
                    session,
                    canonical,
                    settings,
                    user_id_hint=user_id,
                    event_created=event_created_int,
                    force_payment_failed_at=stripe_created_at,
                )
                if account is not None:
                    resolved_user_id = account.user_id
        elif event_type == "charge.refunded":
            await reverse_refunded_credits_idempotent(
                session,
                charge_obj=data_obj,
                stripe_event_id=event_id,
            )
            if resolved_user_id is None and customer_id:
                resolved_user_id = await _resolve_user_id_for_customer(session, customer_id)
        elif event_type == "customer.deleted" and customer_id:
            account = await unlink_deleted_customer(
                session,
                customer_id=customer_id,
                event_created=event_created_int,
            )
            if account is not None:
                resolved_user_id = account.user_id

        await _mark_webhook_status(
            session,
            event_id=event_id,
            status="processed",
            user_id=resolved_user_id,
            customer_id=customer_id,
            subscription_id=sub_id,
        )
    except Exception as exc:
        await _mark_webhook_status(
            session,
            event_id=event_id,
            status="failed",
            user_id=resolved_user_id,
            customer_id=customer_id,
            subscription_id=sub_id,
            error_summary=str(exc),
        )
        setup_logging()
        _LOGGER.warning(
            "billing.webhook_failed",
            extra={
                "fields": {
                    "event": "billing.webhook_failed",
                    "stripe_event_id": event_id,
                    "event_type": event_type,
                    "error": sanitize_error_message(str(exc)),
                }
            },
        )
        raise

    setup_logging()
    _LOGGER.info(
        "billing.webhook_processed",
        extra={
            "fields": {
                "event": "billing.webhook_processed",
                "stripe_event_id": event_id,
                "event_type": event_type,
                "user_id": str(resolved_user_id) if resolved_user_id else None,
            }
        },
    )
    return {"received": True, "status": "processed", "eventId": event_id}


async def _handle_checkout_completed(
    session: AsyncSession,
    *,
    data_obj: dict[str, Any],
    event_id: str,
    event_created: int,
    customer_id: str | None,
    sub_id: str | None,
    user_id: uuid.UUID | None,
    settings: Settings,
    gateway: BillingStripeGateway | None,
) -> uuid.UUID | None:
    target_user_id = user_id or await _resolve_user_id_for_customer(session, customer_id)
    mode = str(data_obj.get("mode") or "").lower()
    payment_status = str(data_obj.get("payment_status") or "").lower()

    if mode == "subscription" and sub_id:
        canonical = await _fetch_canonical_subscription(
            sub_id=sub_id,
            fallback_obj=None,
            gateway=gateway,
        )
        if canonical is not None:
            account = await sync_subscription_to_account(
                session,
                canonical,
                settings,
                user_id_hint=target_user_id,
                event_created=event_created,
                clear_payment_failed=True,
            )
            if account is not None:
                return account.user_id
        return target_user_id

    if mode == "payment" and payment_status == "paid" and target_user_id is not None:
        metadata = data_obj.get("metadata") if isinstance(data_obj.get("metadata"), dict) else {}
        pack = match_pack_by_code(
            str(metadata.get("pack_code") or "").strip() or None,
            settings,
        )
        if pack is None:
            line_items = (data_obj.get("line_items") or {}).get("data") or []
            for item in line_items:
                if isinstance(item, dict):
                    price = item.get("price")
                    pid = price.get("id") if isinstance(price, dict) else None
                    pack = match_pack_by_price_id(pid, settings)
                    if pack is not None:
                        break
        if pack is not None:
            await grant_topup_credits_idempotent(
                session,
                user_id=target_user_id,
                pack_code=pack.code,
                credits=pack.runs,
                checkout_session_id=_extract_id(data_obj.get("id")),
                payment_intent_id=_extract_id(data_obj.get("payment_intent")),
                stripe_event_id=event_id,
                customer_id=customer_id,
            )

    return target_user_id
