"""Integration tests for admin-only Stripe billing audit endpoints."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.main import app
from app.persistence import session as session_module
from app.persistence.models import (
    BillingAccount,
    BillingCreditLedger,
    StripeWebhookEvent,
    User,
)
from app.persistence.session import get_sessionmaker


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


async def _signup_user(
    client: AsyncClient,
    *,
    email: str,
    password: str = "StrongPass123!",
    display_name: str = "Test User",
) -> dict[str, Any]:
    resp = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": password, "name": display_name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["user"]


async def _promote_admin(email: str) -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        user = (
            await session.execute(select(User).where(User.email == email))
        ).scalar_one()
        user.role = "admin"
        await session.commit()


def test_admin_billing_endpoints_enforce_rbac_and_no_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_supersecret_never_leak_999")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_supersecret_never_leak_999")
    monkeypatch.setenv("STRIPE_PRICE_PRO_MONTHLY", "price_pro_m")

    async def _run() -> None:
        try:
            suffix = uuid.uuid4().hex[:8]
            member_email = f"member-audit-{suffix}@example.com"
            admin_email = f"admin-audit-{suffix}@example.com"

            # Unauthenticated -> 401
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as anon:
                for path in (
                    "/api/admin/billing/overview",
                    "/api/admin/billing/accounts",
                    "/api/admin/billing/webhooks",
                ):
                    r = await anon.get(path)
                    assert r.status_code == 401

            # Member -> 403
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as member:
                await _signup_user(member, email=member_email)
                for path in (
                    "/api/admin/billing/overview",
                    "/api/admin/billing/accounts",
                    "/api/admin/billing/webhooks",
                ):
                    r = await member.get(path)
                    assert r.status_code == 403

            # Admin -> 200 with Cache-Control: no-store and zero secret leakage
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as admin:
                await _signup_user(admin, email=admin_email, display_name="Billing Admin")
                await _promote_admin(admin_email)

                overview_resp = await admin.get("/api/admin/billing/overview")
                assert overview_resp.status_code == 200
                assert overview_resp.headers.get("cache-control") == "no-store"
                body_text = overview_resp.text
                assert "sk_test_supersecret" not in body_text
                assert "whsec_supersecret" not in body_text
                data = overview_resp.json()
                assert data["config"]["billingEnabled"] is True
                assert data["config"]["stripeKeyConfigured"] is True
                assert data["config"]["webhookSecretConfigured"] is True
                assert data["config"]["proMonthlyConfigured"] is True
        finally:
            await _close_pool()

    asyncio.run(_run())


def test_admin_billing_accounts_and_webhooks_filtering_and_pagination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BILLING_ENABLED", "true")

    async def _run() -> None:
        try:
            suffix = uuid.uuid4().hex[:8]
            admin_email = f"admin-page-{suffix}@example.com"
            u1_email = f"pro-one-{suffix}@example.com"
            u2_email = f"pastdue-two-{suffix}@example.com"

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                await _signup_user(c, email=admin_email, display_name="Admin")
                await _promote_admin(admin_email)

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c1:
                u1 = await _signup_user(c1, email=u1_email, display_name="Pro Alice")
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c2:
                u2 = await _signup_user(c2, email=u2_email, display_name="PastDue Bob")

            now = datetime.now(UTC)
            maker = get_sessionmaker()
            async with maker() as session:
                a1 = BillingAccount(
                    id=uuid.uuid4(),
                    user_id=uuid.UUID(u1["id"]),
                    stripe_customer_id=f"cus_a1_{suffix}",
                    plan_tier="pro",
                    billing_interval="month",
                    subscription_status="active",
                    stripe_subscription_id=f"sub_a1_{suffix}",
                    credit_balance=20,
                    created_at=now - timedelta(minutes=10),
                    updated_at=now - timedelta(minutes=2),
                )
                a2 = BillingAccount(
                    id=uuid.uuid4(),
                    user_id=uuid.UUID(u2["id"]),
                    stripe_customer_id=f"cus_a2_{suffix}",
                    plan_tier="pro",
                    billing_interval="year",
                    subscription_status="past_due",
                    stripe_subscription_id=f"sub_a2_{suffix}",
                    payment_failed_at=now - timedelta(hours=3),
                    credit_balance=5,
                    created_at=now - timedelta(minutes=9),
                    updated_at=now - timedelta(minutes=1),
                )
                session.add_all([a1, a2])
                session.add(
                    BillingCreditLedger(
                        id=uuid.uuid4(),
                        user_id=uuid.UUID(u1["id"]),
                        entry_type="purchase",
                        delta=20,
                        balance_after=20,
                        pack_code="pack_small",
                        stripe_checkout_session_id=f"cs_audit_{suffix}",
                        created_at=now - timedelta(minutes=5),
                    )
                )
                session.add_all(
                    [
                        StripeWebhookEvent(
                            event_id=f"evt_ok_{suffix}",
                            event_type="checkout.session.completed",
                            api_version="2026-12-16.endive",
                            stripe_created_at=now - timedelta(minutes=4),
                            status="processed",
                            stripe_customer_id=f"cus_a1_{suffix}",
                            user_id=uuid.UUID(u1["id"]),
                            payload_sha256="a" * 64,
                            received_at=now - timedelta(minutes=4),
                            processed_at=now - timedelta(minutes=4),
                        ),
                        StripeWebhookEvent(
                            event_id=f"evt_fail_{suffix}",
                            event_type="invoice.payment_failed",
                            api_version="2026-12-16.endive",
                            stripe_created_at=now - timedelta(minutes=3),
                            status="failed",
                            stripe_customer_id=f"cus_a2_{suffix}",
                            user_id=uuid.UUID(u2["id"]),
                            payload_sha256="b" * 64,
                            error_summary="Simulated transient failure",
                            received_at=now - timedelta(minutes=3),
                        ),
                    ]
                )
                await session.commit()

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as admin:
                login = await admin.post(
                    "/api/auth/login",
                    json={"email": admin_email, "password": "StrongPass123!"},
                )
                assert login.status_code == 200

                # Filter accounts by query + paginate with limit=1
                page1 = await admin.get(
                    "/api/admin/billing/accounts",
                    params={"q": suffix, "planTier": "pro", "limit": 1},
                )
                assert page1.status_code == 200
                assert page1.headers.get("cache-control") == "no-store"
                p1 = page1.json()
                assert len(p1["accounts"]) == 1
                assert p1["accounts"][0]["userEmail"] == u2_email
                assert p1["nextCursor"] is not None

                page2 = await admin.get(
                    "/api/admin/billing/accounts",
                    params={
                        "q": suffix,
                        "planTier": "pro",
                        "limit": 1,
                        "cursor": p1["nextCursor"],
                    },
                )
                assert page2.status_code == 200
                p2 = page2.json()
                assert len(p2["accounts"]) == 1
                assert p2["accounts"][0]["userEmail"] == u1_email
                assert p2["accounts"][0]["creditBalance"] == 20

                # Filter accounts by status=past_due
                pd = await admin.get(
                    "/api/admin/billing/accounts",
                    params={"q": suffix, "status": "past_due"},
                )
                assert pd.status_code == 200
                assert [a["userEmail"] for a in pd.json()["accounts"]] == [u2_email]

                # Invalid cursor -> 422
                bad_cursor = await admin.get(
                    "/api/admin/billing/accounts",
                    params={"cursor": "not-valid-base64"},
                )
                assert bad_cursor.status_code == 422

                # Filter webhooks by status=failed & paginate
                wh_all = await admin.get(
                    "/api/admin/billing/webhooks",
                    params={"q": suffix, "limit": 1, "sinceHours": 24},
                )
                assert wh_all.status_code == 200
                assert wh_all.headers.get("cache-control") == "no-store"
                w1 = wh_all.json()
                assert len(w1["events"]) == 1
                assert w1["events"][0]["eventId"] == f"evt_fail_{suffix}"
                assert w1["nextCursor"] is not None

                wh_next = await admin.get(
                    "/api/admin/billing/webhooks",
                    params={"q": suffix, "limit": 1, "cursor": w1["nextCursor"]},
                )
                assert wh_next.status_code == 200
                w2 = wh_next.json()
                assert len(w2["events"]) == 1
                assert w2["events"][0]["eventId"] == f"evt_ok_{suffix}"

                wh_failed = await admin.get(
                    "/api/admin/billing/webhooks",
                    params={"q": suffix, "status": "failed"},
                )
                assert wh_failed.status_code == 200
                assert [e["eventId"] for e in wh_failed.json()["events"]] == [
                    f"evt_fail_{suffix}"
                ]

                # Overview reflects seeded credits and failed webhooks
                ov = (await admin.get("/api/admin/billing/overview")).json()
                assert ov["credits"]["totalPurchased"] >= 20
                assert ov["webhooks"]["failedLast24h"] >= 1
        finally:
            await _close_pool()

    asyncio.run(_run())
