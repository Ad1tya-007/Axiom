"""Integration tests for Stripe billing API, signed idempotent webhooks, credits, refunds, and atomic quotas."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.auth.rate_limit import run_create_rate_limiter
from app.billing.stripe_client import StripeGatewayError
from app.core.config import Settings, load_settings
from app.guardrails.classifier import ClassificationOutcome, PromptGuardVerdict
from app.main import app
from app.persistence import session as session_module
from app.persistence.models import (
    BillingAccount,
    BillingCreditLedger,
    BillingUsageEvent,
    BillingUsagePeriod,
    ResearchRun,
    StripeWebhookEvent,
)
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_WEBHOOK_SECRET = "whsec_integration_test_secret_123456"
_FREE_CONFIG = {"depth": "survey", "sources": "primary", "budget": "tight", "model": "gpt-4o-mini"}
_PRO_MODEL_CONFIG = {"depth": "survey", "sources": "primary", "budget": "tight", "model": "gpt-4.1"}
_PRO_BUDGET_CONFIG = {"depth": "survey", "sources": "primary", "budget": "extended", "model": "gpt-4o-mini"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _sign(payload: bytes, secret: str = _WEBHOOK_SECRET, *, ts: int | None = None) -> str:
    stamp = int(time.time()) if ts is None else ts
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{stamp}.".encode("utf-8") + payload,
        hashlib.sha256,
    ).hexdigest()
    return f"t={stamp},v1={sig}"


def _billing_settings(**overrides: str) -> Settings:
    env: dict[str, str] = {
        "AXIOM_DEMO_MODE": "true",
        "APP_PUBLIC_URL": "https://axiom.example.com",
        "BILLING_ENABLED": "true",
        "STRIPE_SECRET_KEY": "sk_test_51IntegrationMockKey123456",
        "STRIPE_WEBHOOK_SECRET": _WEBHOOK_SECRET,
        "STRIPE_PRICE_PRO_MONTHLY": "price_pro_monthly",
        "STRIPE_PRICE_PRO_ANNUAL": "price_pro_annual",
        "STRIPE_PRICE_PACK_SMALL": "price_pack_small",
        "STRIPE_PRICE_PACK_LARGE": "price_pack_large",
        "BILLING_FREE_MONTHLY_RUNS": "2",
        "BILLING_PRO_MONTHLY_RUNS": "50",
        "BILLING_PACK_SMALL_RUNS": "20",
        "BILLING_PACK_LARGE_RUNS": "50",
        "BILLING_PAST_DUE_GRACE_DAYS": "3",
        "RUN_CREATE_RATE_LIMIT": "100",
    }
    env.update(overrides)
    return load_settings(env)


class _FakeStripeGateway:
    def __init__(self) -> None:
        self.customers: list[dict[str, Any]] = []
        self.checkout_calls: list[dict[str, Any]] = []
        self.portal_calls: list[dict[str, Any]] = []
        self.sessions: dict[str, dict[str, Any]] = {}
        self.subscriptions: dict[str, dict[str, Any]] = {}
        self.fail_next_sub_retrieve = False

    async def create_customer(
        self,
        *,
        email: str,
        name: str | None,
        user_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        cid = f"cus_fake_{uuid.uuid4().hex[:10]}"
        record = {
            "id": cid,
            "email": email,
            "name": name,
            "metadata": {"axiom_user_id": user_id},
            "idempotency_key": idempotency_key,
        }
        self.customers.append(record)
        return record

    async def create_checkout_session(
        self,
        *,
        params: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        sid = f"cs_test_{uuid.uuid4().hex[:12]}"
        self.checkout_calls.append({"id": sid, "params": params, "idempotency_key": idempotency_key})
        return {"id": sid, "url": f"https://checkout.stripe.com/c/pay/{sid}"}

    async def retrieve_checkout_session(self, session_id: str) -> dict[str, Any]:
        if session_id not in self.sessions:
            raise StripeGatewayError("No such checkout session")
        return self.sessions[session_id]

    async def create_portal_session(
        self,
        *,
        customer_id: str,
        return_url: str,
        configuration_id: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        self.portal_calls.append(
            {
                "customer_id": customer_id,
                "return_url": return_url,
                "configuration_id": configuration_id,
                "idempotency_key": idempotency_key,
            }
        )
        return {"id": f"bps_{uuid.uuid4().hex[:10]}", "url": "https://billing.stripe.com/p/session/test"}

    async def retrieve_subscription(self, subscription_id: str) -> dict[str, Any]:
        if self.fail_next_sub_retrieve:
            self.fail_next_sub_retrieve = False
            raise StripeGatewayError("Temporary Stripe outage", retryable=True)
        if subscription_id not in self.subscriptions:
            raise StripeGatewayError("No such subscription")
        return self.subscriptions[subscription_id]


def test_guardrail_before_quota_feature_gates_and_concurrency_race() -> None:
    _upgrade()
    run_create_rate_limiter.reset()
    asyncio.run(_scenario_quotas_and_concurrency())
    run_create_rate_limiter.reset()


async def _scenario_quotas_and_concurrency() -> None:
    settings = _billing_settings(
        AXIOM_DEMO_MODE="false",
        LLM_PROVIDER="openai",
        LLM_API_KEY="sk-test-llm-key",
        SEARCH_PROVIDER="tavily",
        SEARCH_API_KEY="tvly-test-key",
        BILLING_FREE_MONTHLY_RUNS="2",
    )

    classifier_calls = 0

    class _CountingClassifier:
        async def classify(self, prompt: str) -> ClassificationOutcome:
            nonlocal classifier_calls
            classifier_calls += 1
            if "reject-me" in prompt:
                verdict = PromptGuardVerdict(
                    decision="reject",
                    category="too_vague",
                    confidence=0.95,
                    user_message="Please narrow your research question.",
                    suggested_rewrite="How does Postgres MVCC handle vacuum bloat?",
                )
                return ClassificationOutcome(
                    verdict=verdict,
                    effective_decision="reject",
                    reason="too_vague",
                    model="gpt-4o-mini",
                    latency_ms=12,
                )
            verdict = PromptGuardVerdict(
                decision="allow",
                category="valid_research",
                confidence=0.98,
                user_message="",
            )
            return ClassificationOutcome(
                verdict=verdict,
                effective_decision="allow",
                reason="valid_research",
                model="gpt-4o-mini",
                latency_ms=10,
            )

    try:
        transport = ASGITransport(app=app)
        with (
            patch("app.api.runs.get_settings", return_value=settings),
            patch("app.api.billing.get_settings", return_value=settings),
            patch("app.guardrails.service.LlmPromptClassifier", return_value=_CountingClassifier()),
        ):
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                user_obj = await authenticate_client(client, role="user")
                user_id = user_obj.id

                # 1. Layer 1 & Layer 2 rejected prompts burn 0 quota.
                bad1 = await client.post("/api/runs", json={"question": "hello", "config": _FREE_CONFIG})
                assert bad1.status_code == 422
                bad2 = await client.post(
                    "/api/runs",
                    json={"question": "Please reject-me as vague research prompt.", "config": _FREE_CONFIG},
                )
                assert bad2.status_code == 422

                summary_before = (await client.get("/api/billing/summary")).json()
                assert summary_before["usage"]["runsUsed"] == 0
                assert summary_before["usage"]["runsLimit"] == 2

                # 2. Free tier blocks Pro-only models & extended budget BEFORE Layer 2 LLM call.
                calls_before_gate = classifier_calls
                gated_model = await client.post(
                    "/api/runs",
                    json={"question": "How does Raft elect a new leader after partition?", "config": _PRO_MODEL_CONFIG},
                )
                assert gated_model.status_code == 402
                assert gated_model.json()["error"]["code"] == "plan_feature_required"
                assert classifier_calls == calls_before_gate  # Layer 2 skipped!

                gated_budget = await client.post(
                    "/api/runs",
                    json={"question": "How does Raft elect a new leader after partition?", "config": _PRO_BUDGET_CONFIG},
                )
                assert gated_budget.status_code == 402
                assert gated_budget.json()["error"]["code"] == "plan_feature_required"
                assert classifier_calls == calls_before_gate

                # 3. First valid run succeeds (1 of 2 used).
                ok1 = await client.post(
                    "/api/runs",
                    json={"question": "How does Postgres replay WAL records after crash recovery?", "config": _FREE_CONFIG},
                )
                assert ok1.status_code == 201

                # 4. Concurrency race: 5 simultaneous requests when only 1 run remains -> exact 1 wins!
                async def _fire(i: int):
                    return await client.post(
                        "/api/runs",
                        json={
                            "question": f"How does SQLite WAL checkpointing compare to Postgres ({i})?",
                            "config": _FREE_CONFIG,
                        },
                    )

                responses = await asyncio.gather(*(_fire(i) for i in range(5)))
                statuses = sorted(r.status_code for r in responses)
                assert statuses == [201, 402, 402, 402, 402], f"Race leaked quota: {statuses}"

                # 5. Once exhausted, next request fails 402 BEFORE calling Layer 2 classifier.
                calls_at_exhausted = classifier_calls
                exhausted = await client.post(
                    "/api/runs",
                    json={"question": "How do LSM trees compact SSTables in RocksDB?", "config": _FREE_CONFIG},
                )
                assert exhausted.status_code == 402
                assert exhausted.json()["error"]["code"] == "quota_exceeded"
                assert classifier_calls == calls_at_exhausted

                # Verify exact DB state: 2 runs, runs_used == 2, 2 usage events.
                maker = get_sessionmaker()
                async with maker() as db:
                    run_count = int(
                        (await db.scalar(select(func.count()).select_from(ResearchRun).where(ResearchRun.user_id == user_id)))
                        or 0
                    )
                    usage = await db.scalar(
                        select(BillingUsagePeriod).where(BillingUsagePeriod.user_id == user_id)
                    )
                    events_count = int(
                        (await db.scalar(select(func.count()).select_from(BillingUsageEvent).where(BillingUsageEvent.user_id == user_id)))
                        or 0
                    )
                    assert run_count == 2
                    assert usage is not None and usage.runs_used == 2
                    assert events_count == 2

            # 6. Admin bypasses quota and model/budget feature gates.
            async with AsyncClient(transport=transport, base_url="http://test") as admin_client:
                await authenticate_client(admin_client, role="admin")
                admin_summary = (await admin_client.get("/api/billing/summary")).json()
                assert admin_summary["usage"]["unlimited"] is True
                admin_run = await admin_client.post(
                    "/api/runs",
                    json={"question": "How does B-tree latch crabbing work in Postgres?", "config": _PRO_MODEL_CONFIG},
                )
                assert admin_run.status_code == 201
    finally:
        await _close_pool()


def test_topup_packs_double_credit_idempotency_consumption_and_refund_clamping() -> None:
    _upgrade()
    asyncio.run(_scenario_topup_packs_and_refunds())


async def _scenario_topup_packs_and_refunds() -> None:
    settings = _billing_settings(BILLING_FREE_MONTHLY_RUNS="1", BILLING_PACK_SMALL_RUNS="3")
    gateway = _FakeStripeGateway()
    try:
        transport = ASGITransport(app=app)
        with (
            patch("app.api.runs.get_settings", return_value=settings),
            patch("app.api.billing.get_settings", return_value=settings),
            patch("app.auth.dependencies.get_settings", return_value=settings),
            patch("app.api.billing.get_stripe_gateway", return_value=gateway),
        ):
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                user_a = await authenticate_client(client, role="user")
                user_a_id = str(user_a.id)

                # Exhaust the 1 free monthly run.
                r1 = await client.post(
                    "/api/runs",
                    json={"question": "How does Postgres autovacuum prevent wraparound?", "config": _FREE_CONFIG},
                )
                assert r1.status_code == 201
                r2 = await client.post(
                    "/api/runs",
                    json={"question": "How does Postgres HOT update work?", "config": _FREE_CONFIG},
                )
                assert r2.status_code == 402

                # CSRF origin rejection on checkout mutation.
                csrf_fail = await client.post(
                    "/api/billing/checkout",
                    json={"kind": "pack", "packCode": "pack_small"},
                    headers={"Origin": "https://evil.attacker.example"},
                )
                assert csrf_fail.status_code == 403

                # Valid top-up pack checkout anchors URLs to APP_PUBLIC_URL.
                chk = await client.post(
                    "/api/billing/checkout",
                    json={"kind": "pack", "packCode": "pack_small"},
                    headers={"Origin": "https://axiom.example.com", "Idempotency-Key": "click-1"},
                )
                assert chk.status_code == 200
                sid = chk.json()["sessionId"]
                assert len(gateway.checkout_calls) == 1
                params = gateway.checkout_calls[0]["params"]
                assert params["mode"] == "payment"
                assert params["line_items"] == [{"price": "price_pack_small", "quantity": 1}]
                assert params["success_url"].startswith("https://axiom.example.com/settings?billing=success")
                assert params["cancel_url"] == "https://axiom.example.com/settings?billing=canceled"

                customer_id = gateway.customers[0]["id"]
                pi_id = f"pi_{uuid.uuid4().hex[:10]}"
                gateway.sessions[sid] = {
                    "id": sid,
                    "mode": "payment",
                    "payment_status": "paid",
                    "customer": customer_id,
                    "client_reference_id": user_a_id,
                    "payment_intent": pi_id,
                    "metadata": {"axiom_user_id": user_a_id, "kind": "pack", "pack_code": "pack_small"},
                }

                # Sync #1 credits 3 runs.
                sync1 = await client.post("/api/billing/checkout/sync", json={"sessionId": sid})
                assert sync1.status_code == 200
                assert sync1.json()["creditsGranted"] == 3
                assert sync1.json()["summary"]["usage"]["creditBalance"] == 3

                # Sync #2 must NOT double-credit.
                sync2 = await client.post("/api/billing/checkout/sync", json={"sessionId": sid})
                assert sync2.status_code == 200
                assert sync2.json()["creditsGranted"] == 0
                assert sync2.json()["summary"]["usage"]["creditBalance"] == 3

                # Signed webhook for the SAME checkout session must ALSO NOT double-credit!
                evt_payload = json.dumps(
                    {
                        "id": f"evt_pack_{uuid.uuid4().hex[:8]}",
                        "type": "checkout.session.completed",
                        "created": int(time.time()),
                        "data": {"object": gateway.sessions[sid]},
                    }
                ).encode("utf-8")
                wh = await client.post(
                    "/api/billing/webhook",
                    content=evt_payload,
                    headers={"Stripe-Signature": _sign(evt_payload), "Content-Type": "application/json"},
                )
                assert wh.status_code == 200
                summary_after_wh = (await client.get("/api/billing/summary")).json()
                assert summary_after_wh["usage"]["creditBalance"] == 3

                # User now consumes 2 of the 3 top-up credits (leaving 1 credit).
                for idx in range(2):
                    res = await client.post(
                        "/api/runs",
                        json={"question": f"How does Postgres visibility map optimize index-only scans ({idx})?", "config": _FREE_CONFIG},
                    )
                    assert res.status_code == 201
                summary_mid = (await client.get("/api/billing/summary")).json()
                assert summary_mid["usage"]["creditBalance"] == 1

                # Full charge.refunded arrives -> user had 3 bought, 1 left -> clamps cleanly to 0 (never negative!).
                refund_event_id = f"evt_ref_{uuid.uuid4().hex[:8]}"
                refund_payload = json.dumps(
                    {
                        "id": refund_event_id,
                        "type": "charge.refunded",
                        "created": int(time.time()),
                        "data": {
                            "object": {
                                "id": f"ch_{uuid.uuid4().hex[:8]}",
                                "customer": customer_id,
                                "payment_intent": pi_id,
                                "amount": 900,
                                "amount_refunded": 900,
                            }
                        },
                    }
                ).encode("utf-8")
                ref_resp = await client.post(
                    "/api/billing/webhook",
                    content=refund_payload,
                    headers={"Stripe-Signature": _sign(refund_payload), "Content-Type": "application/json"},
                )
                assert ref_resp.status_code == 200
                summary_refunded = (await client.get("/api/billing/summary")).json()
                assert summary_refunded["usage"]["creditBalance"] == 0

                # Duplicate refund webhook is a no-op.
                ref_dup = await client.post(
                    "/api/billing/webhook",
                    content=refund_payload,
                    headers={"Stripe-Signature": _sign(refund_payload), "Content-Type": "application/json"},
                )
                assert ref_dup.status_code == 200
                assert ref_dup.json().get("duplicate") is True

                # Verify ledger integrity in Postgres.
                maker = get_sessionmaker()
                async with maker() as db:
                    rows = list(
                        (
                            await db.scalars(
                                select(BillingCreditLedger)
                                .where(BillingCreditLedger.user_id == uuid.UUID(user_a_id))
                                .order_by(BillingCreditLedger.created_at.asc())
                            )
                        ).all()
                    )
                    assert [row.entry_type for row in rows] == ["purchase", "consume", "consume", "refund"]
                    assert [row.delta for row in rows] == [3, -1, -1, -1]
                    assert rows[-1].balance_after == 0

            # IDOR check: user B cannot sync user A's checkout session.
            async with AsyncClient(transport=transport, base_url="http://test") as client_b:
                await authenticate_client(client_b, role="user")
                idor = await client_b.post("/api/billing/checkout/sync", json={"sessionId": sid})
                assert idor.status_code == 404
    finally:
        await _close_pool()


def test_subscription_lifecycle_out_of_order_retry_and_portal() -> None:
    _upgrade()
    asyncio.run(_scenario_subscription_lifecycle())


async def _scenario_subscription_lifecycle() -> None:
    settings = _billing_settings(BILLING_PAST_DUE_GRACE_DAYS="2")
    gateway = _FakeStripeGateway()
    now_ts = int(time.time())
    period_start = now_ts - 3600
    period_end = now_ts + 86400 * 30

    try:
        transport = ASGITransport(app=app)
        with (
            patch("app.api.runs.get_settings", return_value=settings),
            patch("app.api.billing.get_settings", return_value=settings),
            patch("app.auth.dependencies.get_settings", return_value=settings),
            patch("app.api.billing.get_stripe_gateway", return_value=gateway),
        ):
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                user_obj = await authenticate_client(client, role="user")
                user_id = str(user_obj.id)

                # Start Pro Annual checkout.
                chk = await client.post(
                    "/api/billing/checkout",
                    json={"kind": "subscription", "plan": "pro", "interval": "year"},
                )
                assert chk.status_code == 200
                customer_id = gateway.customers[0]["id"]
                assert gateway.checkout_calls[0]["params"]["line_items"] == [
                    {"price": "price_pro_annual", "quantity": 1}
                ]

                sub_id = f"sub_{uuid.uuid4().hex[:10]}"
                gateway.subscriptions[sub_id] = {
                    "id": sub_id,
                    "customer": customer_id,
                    "status": "active",
                    "cancel_at_period_end": False,
                    "metadata": {"axiom_user_id": user_id},
                    "items": {
                        "data": [
                            {
                                "current_period_start": period_start,
                                "current_period_end": period_end,
                                "price": {"id": "price_pro_annual", "recurring": {"interval": "year"}},
                            }
                        ]
                    },
                }

                # Webhook call works WITHOUT any session cookies or Origin header (CSRF-exempt),
                # while invalid signature is rejected with 400.
                async with AsyncClient(transport=transport, base_url="http://test") as stripe_sender:
                    sub_evt_id = f"evt_sub_create_{uuid.uuid4().hex[:8]}"
                    sub_payload = json.dumps(
                        {
                            "id": sub_evt_id,
                            "type": "customer.subscription.created",
                            "created": now_ts + 10,
                            "data": {"object": gateway.subscriptions[sub_id]},
                        }
                    ).encode("utf-8")

                    bad_sig = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=sub_payload,
                        headers={"Stripe-Signature": "t=123,v1=deadbeef"},
                    )
                    assert bad_sig.status_code == 400

                    # Simulate transient Stripe outage -> returns 500 and marks row failed, then retry succeeds!
                    gateway.fail_next_sub_retrieve = True
                    transient_fail = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=sub_payload,
                        headers={"Stripe-Signature": _sign(sub_payload)},
                    )
                    assert transient_fail.status_code == 500

                    retry_ok = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=sub_payload,
                        headers={"Stripe-Signature": _sign(sub_payload)},
                    )
                    assert retry_ok.status_code == 200
                    assert retry_ok.json()["status"] == "processed"

                # User is now Pro Annual -> gpt-4.1 and extended budget work, duplicate checkout returns 409!
                summary = (await client.get("/api/billing/summary")).json()
                assert summary["planTier"] == "pro"
                assert summary["billingInterval"] == "year"
                assert summary["subscriptionStatus"] == "active"
                assert summary["canManageBilling"] is True

                pro_run = await client.post(
                    "/api/runs",
                    json={"question": "How does distributed snapshot isolation work in CockroachDB?", "config": _PRO_MODEL_CONFIG},
                )
                assert pro_run.status_code == 201
                pro_run_id = pro_run.json()["id"]

                dup_sub = await client.post(
                    "/api/billing/checkout",
                    json={"kind": "subscription", "plan": "pro", "interval": "month"},
                )
                assert dup_sub.status_code == 409
                assert dup_sub.json()["error"]["code"] == "already_subscribed"

                # Billing portal session is anchored to APP_PUBLIC_URL.
                portal = await client.post("/api/billing/portal")
                assert portal.status_code == 200
                assert portal.json()["url"].startswith("https://billing.stripe.com/")
                assert gateway.portal_calls[-1]["return_url"] == "https://axiom.example.com/settings?billing=portal_return"

                # Out-of-order older webhook (created < now_ts + 10) must NOT clobber active Pro state.
                async with AsyncClient(transport=transport, base_url="http://test") as stripe_sender:
                    stale_sub = {**gateway.subscriptions[sub_id], "status": "canceled"}
                    gateway.subscriptions[sub_id] = stale_sub
                    stale_payload = json.dumps(
                        {
                            "id": f"evt_stale_{uuid.uuid4().hex[:8]}",
                            "type": "customer.subscription.updated",
                            "created": now_ts - 50,
                            "data": {"object": stale_sub},
                        }
                    ).encode("utf-8")
                    stale_resp = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=stale_payload,
                        headers={"Stripe-Signature": _sign(stale_payload)},
                    )
                    assert stale_resp.status_code == 200
                    assert (await client.get("/api/billing/summary")).json()["subscriptionStatus"] == "active"

                    # invoice.payment_failed older than 2-day grace -> blocks new runs with 402 payment_past_due.
                    gateway.subscriptions[sub_id] = {
                        **gateway.subscriptions[sub_id],
                        "status": "past_due",
                    }
                    failed_payload = json.dumps(
                        {
                            "id": f"evt_inv_fail_{uuid.uuid4().hex[:8]}",
                            "type": "invoice.payment_failed",
                            "created": now_ts + 20,
                            "data": {
                                "object": {
                                    "id": "in_fail_1",
                                    "customer": customer_id,
                                    "subscription": sub_id,
                                }
                            },
                        }
                    ).encode("utf-8")
                    fail_resp = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=failed_payload,
                        headers={"Stripe-Signature": _sign(failed_payload)},
                    )
                    assert fail_resp.status_code == 200
                    assert (await client.get("/api/billing/summary")).json()["pastDueGraceActive"] is True

                    # invoice.paid restores active and clears payment_failed_at.
                    gateway.subscriptions[sub_id] = {
                        **gateway.subscriptions[sub_id],
                        "status": "active",
                    }
                    paid_payload = json.dumps(
                        {
                            "id": f"evt_inv_paid_{uuid.uuid4().hex[:8]}",
                            "type": "invoice.paid",
                            "created": now_ts + 30,
                            "data": {
                                "object": {
                                    "id": "in_paid_1",
                                    "customer": customer_id,
                                    "subscription": sub_id,
                                }
                            },
                        }
                    ).encode("utf-8")
                    paid_resp = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=paid_payload,
                        headers={"Stripe-Signature": _sign(paid_payload)},
                    )
                    assert paid_resp.status_code == 200
                    after_paid = (await client.get("/api/billing/summary")).json()
                    assert after_paid["subscriptionStatus"] == "active"
                    assert after_paid["paymentFailedAt"] is None

                    # customer.subscription.deleted downgrades cleanly to Free while past runs remain readable.
                    gateway.subscriptions[sub_id] = {
                        **gateway.subscriptions[sub_id],
                        "status": "canceled",
                    }
                    del_payload = json.dumps(
                        {
                            "id": f"evt_sub_del_{uuid.uuid4().hex[:8]}",
                            "type": "customer.subscription.deleted",
                            "created": now_ts + 40,
                            "data": {"object": gateway.subscriptions[sub_id]},
                        }
                    ).encode("utf-8")
                    del_resp = await stripe_sender.post(
                        "/api/billing/webhook",
                        content=del_payload,
                        headers={"Stripe-Signature": _sign(del_payload)},
                    )
                    assert del_resp.status_code == 200

                after_del = (await client.get("/api/billing/summary")).json()
                assert after_del["planTier"] == "free"
                assert after_del["subscriptionStatus"] == "canceled"

                # Historical Pro run remains fully readable after downgrade!
                old_run = await client.get(f"/api/runs/{pro_run_id}")
                assert old_run.status_code == 200

                # Verify webhook events were logged in stripe_webhook_events.
                maker = get_sessionmaker()
                async with maker() as db:
                    evt_row = await db.get(StripeWebhookEvent, sub_evt_id)
                    assert evt_row is not None
                    assert evt_row.status == "processed"
    finally:
        await _close_pool()
