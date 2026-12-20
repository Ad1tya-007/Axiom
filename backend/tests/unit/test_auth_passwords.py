"""Unit tests for password hashing, rate limiting, CSRF origin checks, and secret redaction."""

from __future__ import annotations

import asyncio

import pytest
from starlette.requests import Request

from app.api.errors import ApiError
from app.auth.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    normalize_email,
    validate_password,
    verify_password,
)
from app.auth.rate_limit import SlidingWindowRateLimiter
from app.auth.sessions import verify_csrf_origin
from app.core.config import load_settings
from app.core.logging import sanitize_url


def test_scrypt_hash_and_verify_round_trip() -> None:
    async def _run() -> None:
        h1 = await hash_password("correct-horse-battery-staple")
        h2 = await hash_password("correct-horse-battery-staple")
        assert h1.startswith("scrypt$32768$8$1$")
        assert h1 != h2
        assert await verify_password("correct-horse-battery-staple", h1) is True
        assert await verify_password("wrong-password-value", h1) is False
        assert await verify_password("correct-horse-battery-staple", None) is False
        assert await verify_password("correct-horse-battery-staple", "not-a-valid-hash") is False

    asyncio.run(_run())


def test_password_policy_and_email_normalization() -> None:
    validate_password("a" * MIN_PASSWORD_LENGTH)
    validate_password("a" * MAX_PASSWORD_LENGTH)
    with pytest.raises(ValueError):
        validate_password("short7!")
    with pytest.raises(ValueError):
        validate_password(" " * 12)
    with pytest.raises(ValueError):
        validate_password("x" * (MAX_PASSWORD_LENGTH + 1))

    assert normalize_email("  Alice.Example+tag@Example.COM ") == "alice.example+tag@example.com"
    for bad in ("", "no-at-sign", "a@b", "a@b..com", "a b@example.com", "@example.com"):
        with pytest.raises(ValueError):
            normalize_email(bad)


def test_sliding_window_rate_limiter() -> None:
    limiter = SlidingWindowRateLimiter()
    for _ in range(3):
        allowed, retry = limiter.check_and_record("ip:1.2.3.4", limit=3, window_seconds=60)
        assert allowed is True
        assert retry == 0
    allowed, retry = limiter.check_and_record("ip:1.2.3.4", limit=3, window_seconds=60)
    assert allowed is False
    assert retry >= 1
    limiter.reset()
    allowed, _ = limiter.check_and_record("ip:1.2.3.4", limit=3, window_seconds=60)
    assert allowed is True


def test_settings_redacts_auth_secrets_and_url_redacts_auth_params() -> None:
    secret_admin = "synthetic-admin-pass-1234"
    secret_session = "synthetic-session-secret-5678"
    secret_google = "synthetic-google-secret-9012"
    secret_resend = "re_synthetic_resend_3456"
    secret_smtp = "synthetic-smtp-pass-7890"
    settings = load_settings(
        {
            "APP_PUBLIC_URL": "https://use-axiom.vercel.app/",
            "ADMIN_SEED_EMAIL": "Admin@Example.Test",
            "ADMIN_SEED_PASSWORD": secret_admin,
            "SESSION_SECRET": secret_session,
            "GOOGLE_CLIENT_ID": "google-client-id",
            "GOOGLE_CLIENT_SECRET": secret_google,
            "RESEND_API_KEY": secret_resend,
            "SMTP_PASSWORD": secret_smtp,
        }
    )
    rendered = repr(settings)
    for forbidden in (secret_admin, secret_session, secret_google, secret_resend, secret_smtp):
        assert forbidden not in rendered
    assert settings.app_public_url == "https://use-axiom.vercel.app"
    assert settings.session_cookie_secure is True
    assert settings.axiom_env == "production"
    assert settings.admin_seed_email == "admin@example.test"
    assert settings.google_oauth_enabled is True

    url = sanitize_url(
        "https://api.example.test/api/runs/1/events?after=5&ticket=secret-ticket&code=oauth-code&state=csrf-state&reset_token=rst-123"
    )
    for leaked in ("secret-ticket", "oauth-code", "csrf-state", "rst-123"):
        assert leaked not in url
    assert "after=5" in url


def _make_request(method: str, headers: dict[str, str]) -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": "/api/runs",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "query_string": b"",
    }
    return Request(scope)


def test_csrf_origin_verification() -> None:
    settings = load_settings(
        {
            "APP_PUBLIC_URL": "https://use-axiom.vercel.app",
            "CORS_ORIGINS": "https://use-axiom.vercel.app,http://localhost:3000",
            "CORS_ORIGIN_REGEX": r"https://use-axiom-[a-z0-9-]+\.vercel\.app",
        }
    )
    # Allowed: safe method, absent headers, configured origin, regex preview, same host.
    verify_csrf_origin(_make_request("GET", {"Origin": "https://evil.example"}), settings)
    verify_csrf_origin(_make_request("POST", {}), settings)
    verify_csrf_origin(_make_request("POST", {"Origin": "https://use-axiom.vercel.app"}), settings)
    verify_csrf_origin(
        _make_request("POST", {"Origin": "https://use-axiom-pr-56.vercel.app"}), settings
    )
    verify_csrf_origin(
        _make_request("POST", {"Referer": "http://localhost:3000/research"}), settings
    )
    verify_csrf_origin(
        _make_request("POST", {"Host": "api.internal:8000", "Origin": "https://api.internal:8000"}),
        settings,
    )

    # Blocked: cross-site Origin or Referer.
    with pytest.raises(ApiError) as exc_info:
        verify_csrf_origin(_make_request("POST", {"Origin": "https://evil.example.com"}), settings)
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "csrf_failed"

    with pytest.raises(ApiError) as exc_info:
        verify_csrf_origin(
            _make_request("DELETE", {"Referer": "https://evil.example.com/attack"}), settings
        )
    assert exc_info.value.status_code == 403
