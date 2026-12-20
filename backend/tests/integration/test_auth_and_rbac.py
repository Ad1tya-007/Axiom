"""Integration tests for authentication, RBAC, run ownership, SSE tickets, and admin seeding."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.auth.rate_limit import auth_rate_limiter
from app.auth.seed import ensure_seeded_admin
from app.core.config import load_settings
from app.main import app
from app.persistence import session as session_module
from app.persistence.models import SseTicket
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import TEST_PASSWORD, authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_RUN_BODY = {
    "question": "How does Postgres replay a WAL record after a crash?",
    "config": {"depth": "survey", "sources": "primary", "budget": "tight"},
}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_signup_login_logout_change_password_and_csrf() -> None:
    _upgrade()
    auth_rate_limiter.reset()
    asyncio.run(_run(_auth_lifecycle()))


def test_rbac_run_ownership_and_sse_tickets() -> None:
    _upgrade()
    auth_rate_limiter.reset()
    asyncio.run(_run(_rbac_and_ownership()))


def test_admin_seeding_idempotency_and_cli() -> None:
    _upgrade()
    auth_rate_limiter.reset()
    asyncio.run(_run(_admin_seeding_flow()))


async def _run(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


async def _auth_lifecycle() -> None:
    transport = ASGITransport(app=app)
    email = f"alice-{uuid.uuid4().hex[:10]}@example.test"

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Unauthenticated session check returns 200 authenticated=false with no-store.
        sess = await client.get("/api/auth/session")
        assert sess.status_code == 200
        assert sess.headers.get("cache-control") == "no-store"
        assert sess.json()["authenticated"] is False
        assert sess.json()["user"] is None

        # Protected routes reject unauthenticated callers with 401.
        assert (await client.get("/api/auth/me")).status_code == 401
        assert (await client.get("/api/runs")).status_code == 401
        assert (await client.post("/api/runs", json=_RUN_BODY)).status_code == 401
        assert (await client.get("/api/evaluations/results")).status_code == 401
        assert (
            await client.post("/api/evaluations/run", json={"questionIds": ["b01"]})
        ).status_code == 401
        assert (await client.get("/api/evaluations/export")).status_code == 401
        assert (await client.get(f"/api/runs/{uuid.uuid4()}/events")).status_code == 401

        # Signup strictly rejects role tampering.
        tampered = await client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": TEST_PASSWORD,
                "name": "Alice",
                "role": "admin",
            },
        )
        assert tampered.status_code == 422

        # Normal signup succeeds with role="user" and HttpOnly Lax cookie.
        signed_up = await client.post(
            "/api/auth/signup",
            json={"email": f"  {email.upper()} ", "password": TEST_PASSWORD, "name": "Alice"},
        )
        assert signed_up.status_code == 201, signed_up.text
        set_cookie = signed_up.headers.get("set-cookie", "").lower()
        assert "axiom_session=" in set_cookie
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie
        user_payload = signed_up.json()["user"]
        assert user_payload["email"] == email
        assert user_payload["role"] == "user"
        assert user_payload["hasPassword"] is True
        assert user_payload["providers"] == ["password"]

        # Duplicate signup returns 409.
        dup = await client.post(
            "/api/auth/signup",
            json={"email": email, "password": TEST_PASSWORD},
        )
        assert dup.status_code == 409

        # Authenticated session and /me return the signed-in user.
        me = await client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["email"] == email

        # Cross-site Origin on cookie-authed mutation is rejected with 403.
        csrf_bad = await client.post(
            "/api/runs",
            json=_RUN_BODY,
            headers={"Origin": "https://evil.example.com"},
        )
        assert csrf_bad.status_code == 403
        assert csrf_bad.json()["error"]["code"] == "csrf_failed"

        # Open a second session for the same user (different client).
        async with AsyncClient(transport=transport, base_url="http://test") as second_client:
            bad_login = await second_client.post(
                "/api/auth/login",
                json={"email": email, "password": "wrong-password-123"},
            )
            assert bad_login.status_code == 401

            logged_in = await second_client.post(
                "/api/auth/login",
                json={"email": email, "password": TEST_PASSWORD},
            )
            assert logged_in.status_code == 200
            assert (await second_client.get("/api/auth/me")).status_code == 200

            # Wrong current password is rejected on change-password.
            wrong_cur = await client.post(
                "/api/auth/change-password",
                json={
                    "currentPassword": "wrong-current-password",
                    "newPassword": "rotated-password-9876",
                },
            )
            assert wrong_cur.status_code == 400

            # Valid change-password rotates current cookie and revokes second_client's session.
            old_cookie = client.cookies.get("axiom_session")
            changed = await client.post(
                "/api/auth/change-password",
                json={
                    "currentPassword": TEST_PASSWORD,
                    "newPassword": "rotated-password-9876",
                },
            )
            assert changed.status_code == 200
            new_cookie = client.cookies.get("axiom_session")
            assert new_cookie and new_cookie != old_cookie
            assert (await client.get("/api/auth/me")).status_code == 200
            assert (await second_client.get("/api/auth/me")).status_code == 401

        # Logout revokes current session so replaying cookie fails with 401.
        saved_cookie = client.cookies.get("axiom_session")
        assert saved_cookie
        logged_out = await client.post("/api/auth/logout")
        assert logged_out.status_code == 200
        assert (await client.get("/api/auth/me")).status_code == 401

        client.cookies.set("axiom_session", saved_cookie)
        assert (await client.get("/api/auth/me")).status_code == 401

        # Old password fails login, rotated password succeeds.
        assert (
            await client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD})
        ).status_code == 401
        assert (
            await client.post(
                "/api/auth/login",
                json={"email": email, "password": "rotated-password-9876"},
            )
        ).status_code == 200


async def _rbac_and_ownership() -> None:
    # Seed a legacy pre-auth run (user_id IS NULL).
    maker = get_sessionmaker()
    async with maker() as db:
        legacy_run = await ResearchRepository(db).create_run(
            question="Legacy pre-auth run",
            configuration=_RUN_BODY["config"],
            user_id=None,
        )
    legacy_id = str(legacy_run.id)

    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as user_a,
        AsyncClient(transport=transport, base_url="http://test") as user_b,
        AsyncClient(transport=transport, base_url="http://test") as admin_client,
    ):
        await authenticate_client(user_a, role="user")
        await authenticate_client(user_b, role="user")
        admin_user = await authenticate_client(admin_client, role="admin")

        # User A creates Run A; User B creates Run B.
        res_a = await user_a.post("/api/runs", json=_RUN_BODY)
        assert res_a.status_code == 201
        run_a_id = res_a.json()["id"]

        res_b = await user_b.post("/api/runs", json=_RUN_BODY)
        assert res_b.status_code == 201
        run_b_id = res_b.json()["id"]

        # User A only sees Run A in list_runs.
        list_a = (await user_a.get("/api/runs?limit=100")).json()["runs"]
        ids_a = {item["id"] for item in list_a}
        assert run_a_id in ids_a
        assert run_b_id not in ids_a
        assert legacy_id not in ids_a

        # User A gets 404 (not 403/200) on User B's run and legacy NULL run across all subroutes.
        for forbidden_id in (run_b_id, legacy_id):
            assert (await user_a.get(f"/api/runs/{forbidden_id}")).status_code == 404
            assert (await user_a.get(f"/api/runs/{forbidden_id}/graph")).status_code == 404
            assert (await user_a.get(f"/api/runs/{forbidden_id}/trace")).status_code == 404
            assert (await user_a.get(f"/api/runs/{forbidden_id}/trace/download")).status_code == 404
            assert (await user_a.post(f"/api/runs/{forbidden_id}/pause")).status_code == 404
            assert (await user_a.post(f"/api/runs/{forbidden_id}/events-ticket")).status_code == 404
            assert (
                await user_a.get(f"/api/runs/{forbidden_id}/events", params={"once": "true"})
            ).status_code == 404

        # Regular users get 403 Forbidden on ALL benchmark / evaluation routes.
        for resp in (
            await user_a.get("/api/evaluations/results"),
            await user_a.post("/api/evaluations/run", json={"questionIds": ["b01"]}),
            await user_a.get("/api/evaluations/export"),
        ):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "forbidden"

        # Admin can access benchmark endpoints and sees all runs (including legacy NULL).
        assert (await admin_client.get("/api/evaluations/results")).status_code == 200
        assert (await admin_client.get("/api/evaluations/export")).status_code == 200
        bench = await admin_client.post(
            "/api/evaluations/run",
            json={"questionIds": ["b01"], "autoApprove": True, "mode": "demo"},
        )
        assert bench.status_code == 202
        bench_run_id = bench.json()["runIds"]["b01"]

        async with maker() as db:
            stored_bench = await ResearchRepository(db).get_run(uuid.UUID(bench_run_id))
        assert stored_bench.user_id == admin_user.id

        admin_all_ids = {
            item["id"] for item in (await admin_client.get("/api/runs?limit=100")).json()["runs"]
        }
        assert {run_a_id, run_b_id, legacy_id, bench_run_id} <= admin_all_ids

        admin_mine_ids = {
            item["id"]
            for item in (await admin_client.get("/api/runs?limit=100&mine=true")).json()["runs"]
        }
        assert bench_run_id in admin_mine_ids
        assert run_a_id not in admin_mine_ids
        assert legacy_id not in admin_mine_ids

        # Cancel the unstarted benchmark run so it does not linger as active for later tests.
        cancelled = await admin_client.post(f"/api/runs/{bench_run_id}/cancel")
        assert cancelled.status_code == 200

        # SSE tickets: single-use, run-scoped, and expiry-checked.
        ticket_resp = await user_a.post(f"/api/runs/{run_a_id}/events-ticket")
        assert ticket_resp.status_code == 200
        assert ticket_resp.headers.get("cache-control") == "no-store"
        ticket_data = ticket_resp.json()
        assert ticket_data["expiresIn"] == 30
        raw_ticket = ticket_data["ticket"]

        async with AsyncClient(transport=transport, base_url="http://test") as anon_client:
            # Wrong run_id rejected with 401 (and does not consume Run A's ticket).
            wrong_run = await anon_client.get(
                f"/api/runs/{run_b_id}/events",
                params={"once": "true", "ticket": raw_ticket},
            )
            assert wrong_run.status_code == 401

            # Matching run_id succeeds with text/event-stream.
            ok_stream = await anon_client.get(
                f"/api/runs/{run_a_id}/events",
                params={"once": "true", "ticket": raw_ticket},
            )
            assert ok_stream.status_code == 200
            assert "text/event-stream" in ok_stream.headers["content-type"]

            # Replaying the consumed ticket fails with 401.
            replay = await anon_client.get(
                f"/api/runs/{run_a_id}/events",
                params={"once": "true", "ticket": raw_ticket},
            )
            assert replay.status_code == 401

            # Expired ticket fails with 401.
            t2 = (await user_a.post(f"/api/runs/{run_a_id}/events-ticket")).json()["ticket"]
            async with maker() as db:
                await db.execute(
                    update(SseTicket)
                    .where(SseTicket.run_id == uuid.UUID(run_a_id), SseTicket.used_at.is_(None))
                    .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=5))
                )
                await db.commit()
            expired = await anon_client.get(
                f"/api/runs/{run_a_id}/events",
                params={"once": "true", "ticket": t2},
            )
            assert expired.status_code == 401


async def _admin_seeding_flow() -> None:
    maker = get_sessionmaker()
    seed_email = f"seed-admin-{uuid.uuid4().hex[:10]}@example.test"
    initial_pw = "initial-seed-password-123"
    rotated_pw = "rotated-admin-password-456"

    # Skips cleanly when env vars are omitted.
    assert await ensure_seeded_admin(maker, load_settings({})) == "skipped"

    base_env = {
        "ADMIN_SEED_EMAIL": seed_email,
        "ADMIN_SEED_PASSWORD": initial_pw,
        "ADMIN_SEED_NAME": "Seed Admin",
    }
    assert await ensure_seeded_admin(maker, load_settings(base_env)) == "created"
    assert await ensure_seeded_admin(maker, load_settings(base_env)) == "exists"

    # Admin logs in and rotates password in-app.
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/auth/login", json={"email": seed_email, "password": initial_pw}
        )
        assert login.status_code == 200
        assert login.json()["user"]["role"] == "admin"

        changed = await client.post(
            "/api/auth/change-password",
            json={"currentPassword": initial_pw, "newPassword": rotated_pw},
        )
        assert changed.status_code == 200

        # Subsequent boot seeding MUST preserve the rotated password by default.
        assert await ensure_seeded_admin(maker, load_settings(base_env)) == "exists"
        assert (await client.get("/api/auth/me")).status_code == 200

        # Explicit reset flag overwrites password and revokes existing sessions.
        reset_env = {**base_env, "ADMIN_SEED_RESET_PASSWORD": "true"}
        assert await ensure_seeded_admin(maker, load_settings(reset_env)) == "updated"
        assert (await client.get("/api/auth/me")).status_code == 401
        assert (
            await client.post("/api/auth/login", json={"email": seed_email, "password": initial_pw})
        ).status_code == 200

    # Verify CLI entrypoint works idempotently and never echoes password.
    cli_env = os.environ.copy()
    cli_env.update(base_env)
    proc = subprocess.run(
        [sys.executable, "-m", "app.cli", "seed-admin"],
        cwd=BACKEND,
        env=cli_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "admin_seed=exists" in proc.stdout
    assert initial_pw not in proc.stdout
    assert initial_pw not in proc.stderr
