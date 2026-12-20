"""Integration tests for password reset, delivery channels, rate limiting, and session revocation."""

from __future__ import annotations

import asyncio
import json
import re
import smtplib
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.api.auth import FORGOT_PASSWORD_MESSAGE
from app.auth import email as email_module
from app.auth.email import RESEND_EMAILS_URL, is_local_dev_fallback_allowed
from app.auth.rate_limit import auth_rate_limiter
from app.auth.sessions import hash_token
from app.core.config import load_settings
from app.main import app
from app.persistence import session as session_module
from app.persistence.models import PasswordResetToken, User
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import TEST_PASSWORD, create_test_user_and_session

BACKEND = Path(__file__).resolve().parents[2]
_RESET_LINK_RE = re.compile(r"https?://[^\s\"']+/reset-password\?token=([A-Za-z0-9_\-]+)")


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _run(coro) -> None:
    async def _wrapper() -> None:
        try:
            await coro
        finally:
            await _close_pool()

    asyncio.run(_wrapper())


def _extract_token(text: str) -> str:
    match = _RESET_LINK_RE.search(text)
    assert match is not None, f"Reset link not found in: {text}"
    return match.group(1)


def _clear_email_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "RESEND_API_KEY",
        "EMAIL_FROM",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_USE_TLS",
    ):
        monkeypatch.delenv(key, raising=False)


def test_local_dev_fallback_guard() -> None:
    assert is_local_dev_fallback_allowed(
        load_settings({"APP_PUBLIC_URL": "http://localhost:3000", "AXIOM_ENV": "development"})
    )
    assert is_local_dev_fallback_allowed(
        load_settings({"APP_PUBLIC_URL": "http://127.0.0.1:3000", "AXIOM_ENV": "development"})
    )
    assert not is_local_dev_fallback_allowed(
        load_settings({"APP_PUBLIC_URL": "http://localhost:3000", "AXIOM_ENV": "production"})
    )
    assert not is_local_dev_fallback_allowed(
        load_settings(
            {"APP_PUBLIC_URL": "https://use-axiom.vercel.app", "AXIOM_ENV": "development"}
        )
    )
    assert not is_local_dev_fallback_allowed(
        load_settings(
            {"APP_PUBLIC_URL": "http://localhost.evil.example", "AXIOM_ENV": "development"}
        )
    )


def test_forgot_and_reset_password_via_resend_revokes_all_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _upgrade()
    auth_rate_limiter.reset()
    _clear_email_env(monkeypatch)
    monkeypatch.setenv("APP_PUBLIC_URL", "https://use-axiom.vercel.app")
    monkeypatch.setenv("AXIOM_ENV", "production")
    monkeypatch.setenv("RESEND_API_KEY", "re_synthetic_resend_key_12345")
    monkeypatch.setenv("EMAIL_FROM", "Axiom <noreply@example.com>")

    sent_payloads: list[dict[str, object]] = []

    def _resend_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == RESEND_EMAILS_URL
        assert request.headers.get("authorization") == "Bearer re_synthetic_resend_key_12345"
        sent_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"id": "email_synthetic_001"})

    transport_mock = httpx.MockTransport(_resend_handler)
    monkeypatch.setattr(
        email_module,
        "build_email_http_client",
        lambda: httpx.AsyncClient(transport=transport_mock),
    )

    async def _flow() -> None:
        email = f"reset-user-{uuid.uuid4().hex[:10]}@example.com"
        user, token_a = await create_test_user_and_session(
            role="user",
            email=email,
            password=TEST_PASSWORD,
            verified=True,
        )
        transport = ASGITransport(app=app)
        async with (
            AsyncClient(transport=transport, base_url="https://use-axiom.vercel.app") as device_a,
            AsyncClient(transport=transport, base_url="https://use-axiom.vercel.app") as device_b,
            AsyncClient(transport=transport, base_url="https://use-axiom.vercel.app") as anon,
        ):
            device_a.cookies.set("axiom_session", token_a)
            login_b = await device_b.post(
                "/api/auth/login",
                json={"email": email, "password": TEST_PASSWORD},
            )
            assert login_b.status_code == 200
            assert (await device_a.get("/api/auth/me")).status_code == 200
            assert (await device_b.get("/api/auth/me")).status_code == 200

            # Non-enumerating response for unknown email & invalid email format.
            unknown = await anon.post(
                "/api/auth/forgot-password",
                json={"email": "nobody-here@example.com"},
            )
            assert unknown.status_code == 200
            assert unknown.headers.get("cache-control") == "no-store"
            assert unknown.json() == {"message": FORGOT_PASSWORD_MESSAGE}
            assert len(sent_payloads) == 0

            malformed = await anon.post(
                "/api/auth/forgot-password",
                json={"email": "not-an-email"},
            )
            assert malformed.status_code == 200
            assert malformed.json() == {"message": FORGOT_PASSWORD_MESSAGE}
            assert len(sent_payloads) == 0

            # Request reset for existing active user -> identical 200 payload, email sent via Resend.
            req = await anon.post(
                "/api/auth/forgot-password",
                json={"email": f"  {email.upper()} "},
            )
            assert req.status_code == 200
            assert req.headers.get("cache-control") == "no-store"
            assert req.json() == {"message": FORGOT_PASSWORD_MESSAGE}
            assert len(sent_payloads) == 1

            payload = sent_payloads[0]
            assert payload["from"] == "Axiom <noreply@example.com>"
            assert payload["to"] == [email]
            raw_token = _extract_token(str(payload["text"]))
            assert raw_token not in req.text
            parsed_url = urlsplit(f"https://use-axiom.vercel.app/reset-password?token={raw_token}")
            assert parse_qs(parsed_url.query)["token"] == [raw_token]

            # DB stores only the SHA-256 hash with 30-minute expiry.
            maker = get_sessionmaker()
            async with maker() as db:
                row = await db.scalar(
                    select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
                )
            assert row is not None
            assert row.token_hash == hash_token(raw_token)
            assert row.token_hash != raw_token
            ttl_seconds = (row.expires_at - row.created_at).total_seconds()
            assert 1790 <= ttl_seconds <= 1810

            # Immediate repeat within 60s cooldown returns identical 200 without sending another email.
            cooldown_req = await anon.post(
                "/api/auth/forgot-password",
                json={"email": email},
            )
            assert cooldown_req.status_code == 200
            assert cooldown_req.json() == {"message": FORGOT_PASSWORD_MESSAGE}
            assert len(sent_payloads) == 1

            # Invalid password returns 422 WITHOUT burning the valid reset token.
            weak_reset = await anon.post(
                "/api/auth/reset-password",
                json={"token": raw_token, "newPassword": "short"},
            )
            assert weak_reset.status_code == 422

            # Valid reset succeeds, updates password, and revokes ALL sessions across both devices.
            new_password = "BrandNewResetPassword123!"
            ok_reset = await anon.post(
                "/api/auth/reset-password",
                json={"token": raw_token, "newPassword": new_password},
            )
            assert ok_reset.status_code == 200
            assert ok_reset.json() == {"ok": True}
            assert ok_reset.headers.get("cache-control") == "no-store"

            # Single-use: replaying the same token returns 400 invalid_reset_token.
            replay = await anon.post(
                "/api/auth/reset-password",
                json={"token": raw_token, "newPassword": "AnotherPassword456!"},
            )
            assert replay.status_code == 400
            assert replay.json()["error"]["code"] == "invalid_reset_token"

            # Both existing sessions are immediately revoked.
            assert (await device_a.get("/api/auth/me")).status_code == 401
            assert (await device_b.get("/api/auth/me")).status_code == 401

            # Old password rejected; new password succeeds.
            assert (
                await anon.post(
                    "/api/auth/login",
                    json={"email": email, "password": TEST_PASSWORD},
                )
            ).status_code == 401
            assert (
                await anon.post(
                    "/api/auth/login",
                    json={"email": email, "password": new_password},
                )
            ).status_code == 200

    _run(_flow())


def test_password_reset_expiry_prior_token_invalidation_and_rate_limiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _upgrade()
    auth_rate_limiter.reset()
    _clear_email_env(monkeypatch)
    monkeypatch.setenv("APP_PUBLIC_URL", "http://localhost:3000")
    monkeypatch.setenv("AXIOM_ENV", "development")

    async def _flow() -> None:
        email = f"expiry-{uuid.uuid4().hex[:10]}@example.com"
        user, _ = await create_test_user_and_session(
            role="user",
            email=email,
            password=TEST_PASSWORD,
        )
        captured_tokens: list[str] = []

        async def _capture_email(*, to_email: str, reset_url: str, settings=None) -> str:
            captured_tokens.append(_extract_token(reset_url))
            return "mock"

        monkeypatch.setattr("app.api.auth.send_password_reset_email", _capture_email)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # First token issued.
            r1 = await client.post("/api/auth/forgot-password", json={"email": email})
            assert r1.status_code == 200
            assert len(captured_tokens) == 1
            first_token = captured_tokens[0]

            # Age first token past 60s cooldown so a second token can be issued.
            maker = get_sessionmaker()
            async with maker() as db:
                await db.execute(
                    update(PasswordResetToken)
                    .where(PasswordResetToken.user_id == user.id)
                    .values(created_at=datetime.now(timezone.utc) - timedelta(seconds=120))
                )
                await db.commit()

            r2 = await client.post("/api/auth/forgot-password", json={"email": email})
            assert r2.status_code == 200
            assert len(captured_tokens) == 2
            second_token = captured_tokens[1]

            # First token was invalidated when second token was issued.
            old_attempt = await client.post(
                "/api/auth/reset-password",
                json={"token": first_token, "newPassword": "ValidPassword123!"},
            )
            assert old_attempt.status_code == 400
            assert old_attempt.json()["error"]["code"] == "invalid_reset_token"

            # Expire second token and verify it is rejected.
            async with maker() as db:
                await db.execute(
                    update(PasswordResetToken)
                    .where(PasswordResetToken.token_hash == hash_token(second_token))
                    .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=5))
                )
                await db.commit()

            expired_attempt = await client.post(
                "/api/auth/reset-password",
                json={"token": second_token, "newPassword": "ValidPassword123!"},
            )
            assert expired_attempt.status_code == 400
            assert expired_attempt.json()["error"]["code"] == "invalid_reset_token"

            # Per-IP rate limit on forgot-password (5 requests / 15 min -> 6th returns 429).
            auth_rate_limiter.reset()
            for _ in range(5):
                resp = await client.post(
                    "/api/auth/forgot-password",
                    json={"email": "nobody@example.com"},
                )
                assert resp.status_code == 200
            limited = await client.post(
                "/api/auth/forgot-password",
                json={"email": "nobody@example.com"},
            )
            assert limited.status_code == 429
            assert limited.json()["error"]["code"] == "rate_limited"

    _run(_flow())


def test_smtp_dev_stderr_and_production_no_leak_delivery(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _upgrade()
    auth_rate_limiter.reset()

    # 1. SMTP delivery path.
    _clear_email_env(monkeypatch)
    monkeypatch.setenv("APP_PUBLIC_URL", "https://use-axiom.vercel.app")
    monkeypatch.setenv("AXIOM_ENV", "production")
    monkeypatch.setenv("EMAIL_FROM", "Axiom <noreply@example.com>")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "smtp-user")
    monkeypatch.setenv("SMTP_PASSWORD", "synthetic-smtp-password")
    monkeypatch.setenv("SMTP_USE_TLS", "true")

    smtp_calls: list[dict[str, object]] = []

    class _FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            self.record: dict[str, object] = {
                "host": host,
                "port": port,
                "starttls": False,
                "login": None,
                "message": None,
            }
            smtp_calls.append(self.record)

        def __enter__(self) -> _FakeSMTP:
            return self

        def __exit__(self, *_args) -> None:
            return None

        def ehlo(self) -> None:
            return None

        def starttls(self, *, context=None) -> None:
            assert context is not None
            self.record["starttls"] = True

        def login(self, username: str, password: str) -> None:
            self.record["login"] = (username, password)

        def send_message(self, msg) -> None:
            self.record["message"] = msg

    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    async def _smtp_and_fallbacks() -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            smtp_email = f"smtp-{uuid.uuid4().hex[:10]}@example.com"
            await create_test_user_and_session(role="user", email=smtp_email)
            r_smtp = await client.post("/api/auth/forgot-password", json={"email": smtp_email})
            assert r_smtp.status_code == 200
            assert len(smtp_calls) == 1
            assert smtp_calls[0]["host"] == "smtp.example.com"
            assert smtp_calls[0]["starttls"] is True
            assert smtp_calls[0]["login"] == ("smtp-user", "synthetic-smtp-password")
            msg = smtp_calls[0]["message"]
            assert msg["To"] == smtp_email
            assert _extract_token(msg.as_string())

            # 2. Local development fallback prints [DEV ONLY] reset link to stderr.
            _clear_email_env(monkeypatch)
            monkeypatch.setenv("APP_PUBLIC_URL", "http://localhost:3000")
            monkeypatch.setenv("AXIOM_ENV", "development")
            capsys.readouterr()

            dev_email = f"dev-{uuid.uuid4().hex[:10]}@example.com"
            await create_test_user_and_session(role="user", email=dev_email)
            r_dev = await client.post("/api/auth/forgot-password", json={"email": dev_email})
            assert r_dev.status_code == 200
            dev_io = capsys.readouterr()
            assert "[DEV ONLY]" in dev_io.err
            dev_token = _extract_token(dev_io.err)
            assert dev_token not in r_dev.text

            # 3. Production with no email provider MUST NOT leak token to stderr/stdout/HTTP.
            monkeypatch.setenv("APP_PUBLIC_URL", "https://use-axiom.vercel.app")
            monkeypatch.setenv("AXIOM_ENV", "production")
            capsys.readouterr()

            prod_email = f"prod-{uuid.uuid4().hex[:10]}@example.com"
            await create_test_user_and_session(role="user", email=prod_email)
            r_prod = await client.post("/api/auth/forgot-password", json={"email": prod_email})
            assert r_prod.status_code == 200
            prod_io = capsys.readouterr()
            assert "reset-password?token=" not in prod_io.err
            assert "reset-password?token=" not in prod_io.out
            assert "reset-password?token=" not in r_prod.text

            # 4. Upstream Resend error does not leak API key or token and still returns 200.
            monkeypatch.setenv("RESEND_API_KEY", "re_synthetic_failing_key")
            monkeypatch.setenv("EMAIL_FROM", "Axiom <noreply@example.com>")
            monkeypatch.setattr(
                email_module,
                "build_email_http_client",
                lambda: httpx.AsyncClient(
                    transport=httpx.MockTransport(
                        lambda _req: httpx.Response(502, json={"message": "upstream failure"})
                    )
                ),
            )
            capsys.readouterr()
            fail_email = f"fail-{uuid.uuid4().hex[:10]}@example.com"
            await create_test_user_and_session(role="user", email=fail_email)
            r_fail = await client.post("/api/auth/forgot-password", json={"email": fail_email})
            assert r_fail.status_code == 200
            assert r_fail.json() == {"message": FORGOT_PASSWORD_MESSAGE}
            fail_io = capsys.readouterr()
            assert "re_synthetic_failing_key" not in fail_io.err
            assert "re_synthetic_failing_key" not in fail_io.out
            assert "reset-password?token=" not in fail_io.err

    _run(_smtp_and_fallbacks())
