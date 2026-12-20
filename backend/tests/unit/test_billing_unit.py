"""Unit tests for Stripe billing configuration, secret scrubbing, plans, HMAC signatures, and entitlements."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.api.errors import ApiError
from app.billing.entitlements import compute_effective_entitlements, utc_calendar_month_window
from app.billing.plans import (
    present_billing_catalog,
    resolve_pack_spec,
    resolve_subscription_price,
)
from app.billing.service import _extract_subscription_fields
from app.billing.stripe_client import verify_webhook_signature
from app.core.config import load_settings
from app.core.logging import scrub_secrets
from app.persistence.models import BillingAccount, User


def _sign_stripe_payload(payload: bytes, secret: str, *, timestamp: int | None = None) -> str:
    ts = int(time.time()) if timestamp is None else timestamp
    signed_payload = f"{ts}.".encode("utf-8") + payload
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def _make_user(role: str = "user") -> User:
    now = datetime.now(timezone.utc)
    return User(
        id=uuid.uuid4(),
        email="billing-unit@example.com",
        name="Billing Unit",
        password_hash=None,
        role=role,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def _make_account(user_id: uuid.UUID, **overrides: object) -> BillingAccount:
    now = datetime.now(timezone.utc)
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "user_id": user_id,
        "stripe_customer_id": "cus_test_123",
        "plan_tier": "free",
        "billing_interval": None,
        "subscription_status": "free",
        "stripe_subscription_id": None,
        "stripe_price_id": None,
        "current_period_start": None,
        "current_period_end": None,
        "cancel_at_period_end": False,
        "canceled_at": None,
        "payment_failed_at": None,
        "credit_balance": 0,
        "last_stripe_event_created": None,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return BillingAccount(**defaults)


def test_stripe_secrets_are_redacted_in_settings_and_logs() -> None:
    settings = load_settings(
        {
            "BILLING_ENABLED": "true",
            "STRIPE_SECRET_KEY": "sk_test_51SuperSecretExampleKey123456",
            "STRIPE_WEBHOOK_SECRET": "whsec_SuperSecretWebhookKey123456",
        }
    )
    rendered = repr(settings)
    assert "SuperSecretExampleKey" not in rendered
    assert "SuperSecretWebhookKey" not in rendered

    sample = (
        "Stripe error sk_live_51RealLookingKey123456 rk_test_99RestrictedKey987654 "
        "and whsec_WebhookSecret1234567890"
    )
    scrubbed = scrub_secrets(sample)
    assert "sk_live_" not in scrubbed
    assert "rk_test_" not in scrubbed
    assert "whsec_" not in scrubbed


def test_price_allowlist_and_catalog_never_expose_secrets() -> None:
    settings = load_settings(
        {
            "BILLING_ENABLED": "true",
            "STRIPE_SECRET_KEY": "sk_test_51ExampleKey999999999",
            "STRIPE_PRICE_PRO_MONTHLY": "price_pro_mo",
            "STRIPE_PRICE_PRO_ANNUAL": "price_pro_yr",
            "STRIPE_PRICE_PACK_SMALL": "price_pack_20",
            "STRIPE_PRICE_PACK_LARGE": "price_pack_50",
        }
    )
    assert resolve_subscription_price("pro", "month", settings) == "price_pro_mo"
    assert resolve_subscription_price("pro", "year", settings) == "price_pro_yr"
    assert resolve_pack_spec("pack_small", settings).runs == 20
    assert resolve_pack_spec("pack_large", settings).stripe_price_id == "price_pack_50"

    with pytest.raises(ApiError) as bad_plan:
        resolve_subscription_price("enterprise", "month", settings)
    assert bad_plan.value.status_code == 422

    with pytest.raises(ApiError) as bad_pack:
        resolve_pack_spec("pack_mega", settings)
    assert bad_pack.value.status_code == 422

    catalog = present_billing_catalog(settings)
    serialized = json.dumps(catalog)
    assert "sk_test_" not in serialized
    assert "price_pro_mo" not in serialized
    assert catalog["billingEnabled"] is True
    assert len(catalog["plans"]) == 2
    assert len(catalog["packs"]) == 2


def test_webhook_hmac_verification_accepts_valid_and_rejects_tampered_or_stale() -> None:
    secret = "whsec_unit_test_secret_1234567890"
    payload = json.dumps(
        {
            "id": "evt_test_hmac_1",
            "type": "invoice.paid",
            "created": int(time.time()),
            "data": {"object": {"id": "in_123"}},
        }
    ).encode("utf-8")

    valid_sig = _sign_stripe_payload(payload, secret)
    event = verify_webhook_signature(payload, valid_sig, secret)
    assert event["id"] == "evt_test_hmac_1"

    # Tampered body fails cryptographic verification.
    tampered = payload.replace(b"in_123", b"in_999")
    with pytest.raises(ApiError) as tampered_err:
        verify_webhook_signature(tampered, valid_sig, secret)
    assert tampered_err.value.status_code == 400
    assert tampered_err.value.code == "invalid_webhook_signature"

    # Wrong signing secret fails.
    with pytest.raises(ApiError) as wrong_secret_err:
        verify_webhook_signature(payload, valid_sig, "whsec_other_secret_9876543210")
    assert wrong_secret_err.value.status_code == 400

    # Expired timestamp (>300s) fails replay tolerance.
    stale_sig = _sign_stripe_payload(payload, secret, timestamp=int(time.time()) - 600)
    with pytest.raises(ApiError) as stale_err:
        verify_webhook_signature(payload, stale_sig, secret)
    assert stale_err.value.status_code == 400

    # Missing header fails with 400.
    with pytest.raises(ApiError) as missing_err:
        verify_webhook_signature(payload, None, secret)
    assert missing_err.value.status_code == 400

    # Unconfigured webhook secret fails with 503.
    with pytest.raises(ApiError) as unconfigured_err:
        verify_webhook_signature(payload, valid_sig, "")
    assert unconfigured_err.value.status_code == 503


def test_entitlements_cover_disabled_admin_free_pro_cancel_and_past_due_grace() -> None:
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    user = _make_user("user")
    admin = _make_user("admin")

    disabled = load_settings({"BILLING_ENABLED": "false"})
    ent_disabled = compute_effective_entitlements(None, user, disabled, now)
    assert ent_disabled.unlimited is True

    enabled = load_settings(
        {
            "BILLING_ENABLED": "true",
            "BILLING_FREE_MONTHLY_RUNS": "5",
            "BILLING_PRO_MONTHLY_RUNS": "50",
            "BILLING_PAST_DUE_GRACE_DAYS": "3",
        }
    )

    ent_admin = compute_effective_entitlements(None, admin, enabled, now)
    assert ent_admin.unlimited is True
    assert "gpt-4.1" in ent_admin.allowed_models
    assert "extended" in ent_admin.allowed_budgets

    ent_free = compute_effective_entitlements(None, user, enabled, now)
    assert ent_free.effective_tier == "free"
    assert ent_free.monthly_runs == 5
    assert "gpt-4o-mini" in ent_free.allowed_models
    assert "gpt-4.1" not in ent_free.allowed_models
    assert "extended" not in ent_free.allowed_budgets

    # Pro active with cancel_at_period_end keeps full Pro access until period ends.
    pro_cancel = _make_account(
        user.id,
        plan_tier="pro",
        subscription_status="active",
        cancel_at_period_end=True,
    )
    ent_pro_cancel = compute_effective_entitlements(pro_cancel, user, enabled, now)
    assert ent_pro_cancel.effective_tier == "pro"
    assert ent_pro_cancel.monthly_runs == 50
    assert "gpt-4.1" in ent_pro_cancel.allowed_models

    # Past due within 3-day grace window keeps Pro access with warning flag.
    past_due_ok = _make_account(
        user.id,
        plan_tier="pro",
        subscription_status="past_due",
        payment_failed_at=now - timedelta(days=1),
    )
    ent_grace = compute_effective_entitlements(past_due_ok, user, enabled, now)
    assert ent_grace.effective_tier == "pro"
    assert ent_grace.past_due_grace_active is True
    assert ent_grace.past_due_blocked is False

    # Past due past 3-day grace window blocks runs with past_due_blocked.
    past_due_expired = _make_account(
        user.id,
        plan_tier="pro",
        subscription_status="past_due",
        payment_failed_at=now - timedelta(days=4),
    )
    ent_blocked = compute_effective_entitlements(past_due_expired, user, enabled, now)
    assert ent_blocked.past_due_blocked is True
    assert ent_blocked.past_due_grace_active is False

    # Calendar month window helper handles December -> January rollover.
    start, end = utc_calendar_month_window(datetime(2026, 12, 20, 15, 30, tzinfo=timezone.utc))
    assert start == datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc)


def test_extract_subscription_fields_supports_item_level_and_top_level_periods() -> None:
    modern = _extract_subscription_fields(
        {
            "id": "sub_modern",
            "customer": "cus_1",
            "status": "active",
            "cancel_at_period_end": False,
            "items": {
                "data": [
                    {
                        "current_period_start": 1796083200,
                        "current_period_end": 1798761600,
                        "price": {"id": "price_pro_mo", "recurring": {"interval": "month"}},
                    }
                ]
            },
        }
    )
    assert modern["subscription_id"] == "sub_modern"
    assert modern["interval"] == "month"
    assert modern["current_period_start"] is not None
    assert modern["current_period_end"] > modern["current_period_start"]

    classic = _extract_subscription_fields(
        {
            "id": "sub_classic",
            "customer": "cus_1",
            "status": "active",
            "current_period_start": 1796083200,
            "current_period_end": 1798761600,
            "items": {"data": [{"price": {"id": "price_pro_yr", "recurring": {"interval": "year"}}}]},
        }
    )
    assert classic["interval"] == "year"
    assert classic["current_period_start"] == modern["current_period_start"]
