"""Integration tests for Google OAuth 2.0 (PKCE S256, signed tx cookie, and safe account linking)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.auth import oauth as oauth_module
from app.auth.oauth import (
    GOOGLE_TOKEN_URL,
    GOOGLE_USERINFO_URL,
    OAUTH_TX_COOKIE_NAME,
    OAuthTransaction,
    pkce_challenge_s256,
    sanitize_next_path,
    sign_oauth_tx,
)
from app.auth.rate_limit import auth_rate_limiter
from app.core.config import load_settings
from app.main import app
from app.persistence import session as session_module
from app.persistence.models import OAuthAccount, User
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import TEST_PASSWORD, create_test_user_and_session

BACKEND = Path(__file__).resolve().parents[2]
_CLIENT_ID = "synthetic-google-client-id.apps.googleusercontent.com"
_CLIENT_SECRET = "synthetic-google-client-secret-value"
_SESSION_SECRET = "synthetic-session-signing-secret-32bytes"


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


def _configure_google_env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    enabled: bool = True,
    app_public_url: str = "http://localhost:3000",
    session_secret: str = _SESSION_SECRET,
) -> None:
    monkeypatch.setenv("APP_PUBLIC_URL", app_public_url)
    monkeypatch.setenv("SESSION_SECRET", session_secret)
    if enabled:
        monkeypatch.setenv("GOOGLE_CLIENT_ID", _CLIENT_ID)
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", _CLIENT_SECRET)
    else:
        monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
        monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)


def _fake_id_token(claims: dict[str, object]) -> str:
    def _b64(obj: dict[str, object]) -> str:
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return f"{_b64({'alg': 'RS256', 'typ': 'JWT'})}.{_b64(claims)}.synthetic-sig"


def _mock_google_transport(
    monkeypatch: pytest.MonkeyPatch,
    *,
    sub: str,
    email: str,
    email_verified: bool = True,
    name: str | None = "Alice Example",
    id_token_overrides: dict[str, object] | None = None,
    token_status: int = 200,
    userinfo_status: int = 200,
    captured_token_form: dict[str, str] | None = None,
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == GOOGLE_TOKEN_URL:
            form = {k: v[0] for k, v in parse_qs(request.content.decode("utf-8")).items()}
            if captured_token_form is not None:
                captured_token_form.update(form)
            if token_status != 200:
                return httpx.Response(token_status, json={"error": "invalid_grant"})
            claims: dict[str, object] = {
                "iss": "https://accounts.google.com",
                "aud": _CLIENT_ID,
                "sub": sub,
                "email": email,
                "email_verified": email_verified,
                "nonce": captured_token_form.get("_expected_nonce", "")
                if captured_token_form is not None
                else "",
                "exp": int(time.time()) + 300,
            }
            if id_token_overrides:
                claims.update(id_token_overrides)
            return httpx.Response(
                200,
                json={
                    "access_token": "synthetic-google-access-token",
                    "id_token": _fake_id_token(claims),
                    "token_type": "Bearer",
                },
            )
        if url == GOOGLE_USERINFO_URL:
            if userinfo_status != 200:
                return httpx.Response(userinfo_status, json={"error": "invalid_token"})
            assert request.headers.get("authorization") == "Bearer synthetic-google-access-token"
            return httpx.Response(
                200,
                json={
                    "sub": sub,
                    "email": email,
                    "email_verified": email_verified,
                    "name": name,
                },
            )
        raise AssertionError(f"Unexpected outbound URL: {url}")

    transport = httpx.MockTransport(_handler)
    monkeypatch.setattr(
        oauth_module,
        "build_oauth_http_client",
        lambda: httpx.AsyncClient(transport=transport),
    )


def test_sanitize_next_path_blocks_open_redirects() -> None:
    assert sanitize_next_path(None) == "/research"
    assert sanitize_next_path("") == "/research"
    assert sanitize_next_path("/runs/abc?tab=trace") == "/runs/abc?tab=trace"
    for unsafe in (
        "https://evil.example.com/phish",
        "http://evil.example.com",
        "//evil.example.com/phish",
        "/\\evil.example.com",
        "javascript:alert(1)",
        "/research\r\nSet-Cookie: bad=1",
        "research",
    ):
        assert sanitize_next_path(unsafe) == "/research"


def test_google_oauth_disabled_capability_and_503(monkeypatch: pytest.MonkeyPatch) -> None:
    _upgrade()
    auth_rate_limiter.reset()
    _configure_google_env(monkeypatch, enabled=False)

    async def _flow() -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            sess = await client.get("/api/auth/session")
            assert sess.status_code == 200
            assert sess.json()["googleOAuthEnabled"] is False

            start = await client.get("/api/auth/google/start", follow_redirects=False)
            assert start.status_code == 503
            assert start.json()["error"]["code"] == "google_oauth_disabled"

            cb = await client.get(
                "/api/auth/google/callback",
                params={"code": "abc", "state": "def"},
                follow_redirects=False,
            )
            assert cb.status_code == 503
            assert cb.json()["error"]["code"] == "google_oauth_disabled"

    _run(_flow())


def test_google_oauth_pkce_new_user_and_returning_user(monkeypatch: pytest.MonkeyPatch) -> None:
    _upgrade()
    auth_rate_limiter.reset()
    _configure_google_env(monkeypatch, enabled=True, app_public_url="https://use-axiom.vercel.app")

    email = f"alice-{uuid.uuid4().hex[:10]}@example.com"
    sub = f"google-sub-{uuid.uuid4().hex[:12]}"
    captured_form: dict[str, str] = {}
    _mock_google_transport(
        monkeypatch,
        sub=sub,
        email=email,
        email_verified=True,
        name="Alice Example",
        captured_token_form=captured_form,
    )

    async def _flow() -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="https://use-axiom.vercel.app"
        ) as client:
            # Capability flag flips to True when configured.
            sess = await client.get("/api/auth/session")
            assert sess.status_code == 200
            assert sess.json()["googleOAuthEnabled"] is True

            # Start OAuth with a valid relative next path.
            start = await client.get(
                "/api/auth/google/start",
                params={"next": "/runs?mine=true"},
                follow_redirects=False,
            )
            assert start.status_code == 302
            assert start.headers.get("cache-control") == "no-store"

            set_cookie = start.headers.get("set-cookie", "")
            lower_cookie = set_cookie.lower()
            assert f"{OAUTH_TX_COOKIE_NAME}=" in lower_cookie
            assert "httponly" in lower_cookie
            assert "samesite=lax" in lower_cookie
            assert "secure" in lower_cookie
            assert "path=/api/auth/google" in lower_cookie

            location = urlsplit(start.headers["location"])
            assert location.scheme == "https"
            assert location.netloc == "accounts.google.com"
            query = {k: v[0] for k, v in parse_qs(location.query).items()}
            assert query["client_id"] == _CLIENT_ID
            assert query["redirect_uri"] == "https://use-axiom.vercel.app/api/auth/google/callback"
            assert query["code_challenge_method"] == "S256"
            assert query["scope"] == "openid email profile"
            assert query["prompt"] == "select_account"
            state = query["state"]
            nonce = query["nonce"]
            challenge = query["code_challenge"]
            captured_form["_expected_nonce"] = nonce

            # Complete callback with matching state & cookie.
            callback = await client.get(
                "/api/auth/google/callback",
                params={"code": "synthetic-auth-code", "state": state},
                follow_redirects=False,
            )
            assert callback.status_code == 302
            assert callback.headers["location"] == "/runs?mine=true"
            assert callback.headers.get("cache-control") == "no-store"

            # Verify PKCE S256 verifier sent to Google matches start's code_challenge.
            sent_verifier = captured_form["code_verifier"]
            expected_challenge = base64.urlsafe_b64encode(
                hashlib.sha256(sent_verifier.encode("ascii")).digest()
            ).rstrip(b"=").decode("ascii")
            assert expected_challenge == challenge
            assert pkce_challenge_s256(sent_verifier) == challenge
            assert captured_form["code"] == "synthetic-auth-code"
            assert captured_form["client_secret"] == _CLIENT_SECRET

            # Verify tx cookie is cleared and session cookie is issued.
            all_set_cookies = callback.headers.get_list("set-cookie")
            assert any(
                OAUTH_TX_COOKIE_NAME in c and ("max-age=0" in c.lower() or "expires=" in c.lower())
                for c in all_set_cookies
            )
            assert any("axiom_session=" in c.lower() and "httponly" in c.lower() for c in all_set_cookies)

            # Session is now authenticated as a regular user with Google provider.
            me = await client.get("/api/auth/me")
            assert me.status_code == 200
            user_data = me.json()["user"]
            assert user_data["email"] == email
            assert user_data["name"] == "Alice Example"
            assert user_data["role"] == "user"
            assert user_data["hasPassword"] is False
            assert user_data["providers"] == ["google"]
            first_user_id = user_data["id"]

            # Returning sign-in reuses the exact same user account and sanitizes unsafe next.
            start2 = await client.get(
                "/api/auth/google/start",
                params={"next": "https://evil.example.com/steal"},
                follow_redirects=False,
            )
            query2 = {k: v[0] for k, v in parse_qs(urlsplit(start2.headers["location"]).query).items()}
            captured_form["_expected_nonce"] = query2["nonce"]
            cb2 = await client.get(
                "/api/auth/google/callback",
                params={"code": "synthetic-auth-code-2", "state": query2["state"]},
                follow_redirects=False,
            )
            assert cb2.status_code == 302
            assert cb2.headers["location"] == "/research"
            me2 = await client.get("/api/auth/me")
            assert me2.status_code == 200
            assert me2.json()["user"]["id"] == first_user_id

    _run(_flow())


def test_google_oauth_rejects_state_tampering_expiry_nonce_and_unverified_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _upgrade()
    auth_rate_limiter.reset()
    _configure_google_env(monkeypatch, enabled=True)

    email = f"unverified-{uuid.uuid4().hex[:10]}@example.com"
    sub = f"google-sub-{uuid.uuid4().hex[:12]}"
    captured_form: dict[str, str] = {}
    _mock_google_transport(
        monkeypatch,
        sub=sub,
        email=email,
        email_verified=False,
        captured_token_form=captured_form,
    )

    async def _flow() -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Missing tx cookie -> /login?error=oauth_failed.
            r1 = await client.get(
                "/api/auth/google/callback",
                params={"code": "c1", "state": "s1"},
                follow_redirects=False,
            )
            assert r1.status_code == 302
            assert r1.headers["location"] == "/login?error=oauth_failed"

            # 2. State mismatch -> /login?error=oauth_failed and tx cookie cleared.
            start = await client.get("/api/auth/google/start", follow_redirects=False)
            assert start.status_code == 302
            r2 = await client.get(
                "/api/auth/google/callback",
                params={"code": "c2", "state": "wrong-state-value"},
                follow_redirects=False,
            )
            assert r2.status_code == 302
            assert r2.headers["location"] == "/login?error=oauth_failed"
            assert any(
                OAUTH_TX_COOKIE_NAME in c and ("max-age=0" in c.lower() or "expires=" in c.lower())
                for c in r2.headers.get_list("set-cookie")
            )

            # 3. Tampered signature -> /login?error=oauth_failed.
            client.cookies.clear()
            start3 = await client.get("/api/auth/google/start", follow_redirects=False)
            q3 = {k: v[0] for k, v in parse_qs(urlsplit(start3.headers["location"]).query).items()}
            raw_tx = client.cookies.get(OAUTH_TX_COOKIE_NAME, path="/api/auth/google")
            assert raw_tx
            client.cookies.clear()
            client.cookies.set(OAUTH_TX_COOKIE_NAME, raw_tx[:-4] + "AAAA", path="/api/auth/google")
            r3 = await client.get(
                "/api/auth/google/callback",
                params={"code": "c3", "state": q3["state"]},
                follow_redirects=False,
            )
            assert r3.status_code == 302
            assert r3.headers["location"] == "/login?error=oauth_failed"

            # 4. Expired tx cookie -> /login?error=oauth_failed.
            client.cookies.clear()
            expired_tx = OAuthTransaction(
                state="expired-state",
                code_verifier="a" * 64,
                nonce="expired-nonce",
                next_path="/research",
                exp=int(time.time()) - 5,
            )
            settings = load_settings()
            client.cookies.set(
                OAUTH_TX_COOKIE_NAME,
                sign_oauth_tx(expired_tx, settings),
                path="/api/auth/google",
            )
            r4 = await client.get(
                "/api/auth/google/callback",
                params={"code": "c4", "state": "expired-state"},
                follow_redirects=False,
            )
            assert r4.status_code == 302
            assert r4.headers["location"] == "/login?error=oauth_failed"

            # 5. Unverified email -> /login?error=email_unverified and NO user created.
            client.cookies.clear()
            start5 = await client.get("/api/auth/google/start", follow_redirects=False)
            q5 = {k: v[0] for k, v in parse_qs(urlsplit(start5.headers["location"]).query).items()}
            captured_form["_expected_nonce"] = q5["nonce"]
            r5 = await client.get(
                "/api/auth/google/callback",
                params={"code": "c5", "state": q5["state"]},
                follow_redirects=False,
            )
            assert r5.status_code == 302
            assert r5.headers["location"] == "/login?error=email_unverified"
            assert (await client.get("/api/auth/me")).status_code == 401

        maker = get_sessionmaker()
        async with maker() as db:
            assert (await db.scalar(select(User).where(User.email == email))) is None

        # 6. Nonce mismatch in id_token -> /login?error=oauth_failed.
        _mock_google_transport(
            monkeypatch,
            sub=sub,
            email=email,
            email_verified=True,
            id_token_overrides={"nonce": "different-nonce"},
            captured_token_form=captured_form,
        )
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            start6 = await client.get("/api/auth/google/start", follow_redirects=False)
            q6 = {k: v[0] for k, v in parse_qs(urlsplit(start6.headers["location"]).query).items()}
            captured_form["_expected_nonce"] = q6["nonce"]
            r6 = await client.get(
                "/api/auth/google/callback",
                params={"code": "c6", "state": q6["state"]},
                follow_redirects=False,
            )
            assert r6.status_code == 302
            assert r6.headers["location"] == "/login?error=oauth_failed"

    _run(_flow())


def test_google_oauth_preserves_verified_admin_and_blocks_prehijack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _upgrade()
    auth_rate_limiter.reset()
    _configure_google_env(monkeypatch, enabled=True)

    async def _flow() -> None:
        # Scenario A: Verified existing admin account links Google and preserves role + password.
        admin_email = f"admin-{uuid.uuid4().hex[:10]}@example.com"
        admin_user, _ = await create_test_user_and_session(
            role="admin",
            email=admin_email,
            password=TEST_PASSWORD,
            name="Admin User",
            verified=True,
        )
        admin_sub = f"google-admin-{uuid.uuid4().hex[:12]}"
        captured_admin: dict[str, str] = {}
        _mock_google_transport(
            monkeypatch,
            sub=admin_sub,
            email=admin_email,
            email_verified=True,
            name="Admin Google",
            captured_token_form=captured_admin,
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            start = await client.get("/api/auth/google/start", follow_redirects=False)
            q = {k: v[0] for k, v in parse_qs(urlsplit(start.headers["location"]).query).items()}
            captured_admin["_expected_nonce"] = q["nonce"]
            cb = await client.get(
                "/api/auth/google/callback",
                params={"code": "admin-code", "state": q["state"]},
                follow_redirects=False,
            )
            assert cb.status_code == 302
            assert cb.headers["location"] == "/research"

            me = await client.get("/api/auth/me")
            assert me.status_code == 200
            payload = me.json()["user"]
            assert payload["id"] == str(admin_user.id)
            assert payload["role"] == "admin"
            assert payload["hasPassword"] is True
            assert payload["providers"] == ["password", "google"]

            # Admin still has access to admin-only evaluations and original password still works.
            assert (await client.get("/api/evaluations/results")).status_code == 200
            pw_login = await client.post(
                "/api/auth/login",
                json={"email": admin_email, "password": TEST_PASSWORD},
            )
            assert pw_login.status_code == 200

        # Scenario B: Unverified pre-signup account (pre-hijack defense).
        victim_email = f"victim-{uuid.uuid4().hex[:10]}@example.com"
        attacker_pw = "AttackerPreRegPass123!"
        async with AsyncClient(transport=transport, base_url="http://test") as attacker_client:
            pre_reg = await attacker_client.post(
                "/api/auth/signup",
                json={"email": victim_email, "password": attacker_pw, "name": "Attacker"},
            )
            assert pre_reg.status_code == 201
            assert (await attacker_client.get("/api/auth/me")).status_code == 200

            # Real mailbox owner signs in via Google with verified email.
            victim_sub = f"google-victim-{uuid.uuid4().hex[:12]}"
            captured_victim: dict[str, str] = {}
            _mock_google_transport(
                monkeypatch,
                sub=victim_sub,
                email=victim_email,
                email_verified=True,
                name="Real Owner",
                captured_token_form=captured_victim,
            )
            async with AsyncClient(transport=transport, base_url="http://test") as victim_client:
                start_v = await victim_client.get("/api/auth/google/start", follow_redirects=False)
                qv = {
                    k: v[0]
                    for k, v in parse_qs(urlsplit(start_v.headers["location"]).query).items()
                }
                captured_victim["_expected_nonce"] = qv["nonce"]
                cb_v = await victim_client.get(
                    "/api/auth/google/callback",
                    params={"code": "victim-code", "state": qv["state"]},
                    follow_redirects=False,
                )
                assert cb_v.status_code == 302
                assert cb_v.headers["location"] == "/research"

                victim_me = await victim_client.get("/api/auth/me")
                assert victim_me.status_code == 200
                v_user = victim_me.json()["user"]
                assert v_user["email"] == victim_email
                assert v_user["role"] == "user"
                assert v_user["hasPassword"] is False
                assert v_user["providers"] == ["google"]

            # Attacker's existing session is revoked AND attacker's password is wiped.
            assert (await attacker_client.get("/api/auth/me")).status_code == 401
            attacker_retry = await attacker_client.post(
                "/api/auth/login",
                json={"email": victim_email, "password": attacker_pw},
            )
            assert attacker_retry.status_code == 401

        maker = get_sessionmaker()
        async with maker() as db:
            stored = await db.scalar(select(User).where(User.email == victim_email))
            assert stored is not None
            assert stored.password_hash is None
            assert stored.email_verified_at is not None
            linked = await db.scalar(
                select(OAuthAccount).where(
                    OAuthAccount.user_id == stored.id,
                    OAuthAccount.provider == "google",
                )
            )
            assert linked is not None
            assert linked.provider_subject == victim_sub

        # Scenario C: Inactive user cannot sign in via Google.
        disabled_email = f"disabled-{uuid.uuid4().hex[:10]}@example.com"
        await create_test_user_and_session(
            role="user",
            email=disabled_email,
            password=TEST_PASSWORD,
            is_active=False,
            verified=True,
        )
        captured_disabled: dict[str, str] = {}
        _mock_google_transport(
            monkeypatch,
            sub=f"google-disabled-{uuid.uuid4().hex[:12]}",
            email=disabled_email,
            email_verified=True,
            captured_token_form=captured_disabled,
        )
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            start_d = await client.get("/api/auth/google/start", follow_redirects=False)
            qd = {
                k: v[0]
                for k, v in parse_qs(urlsplit(start_d.headers["location"]).query).items()
            }
            captured_disabled["_expected_nonce"] = qd["nonce"]
            cb_d = await client.get(
                "/api/auth/google/callback",
                params={"code": "disabled-code", "state": qd["state"]},
                follow_redirects=False,
            )
            assert cb_d.status_code == 302
            assert cb_d.headers["location"] == "/login?error=oauth_failed"
            assert (await client.get("/api/auth/me")).status_code == 401

    _run(_flow())
