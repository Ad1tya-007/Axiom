"""Google OAuth 2.0 Authorization Code + PKCE (S256) and safe account linking."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import normalize_email
from app.auth.sessions import revoke_user_sessions
from app.core.config import Settings, get_settings
from app.persistence.models import OAuthAccount, User

GOOGLE_PROVIDER = "google"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_VALID_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})

OAUTH_TX_COOKIE_NAME = "axiom_oauth_tx"
OAUTH_TX_COOKIE_PATH = "/api/auth/google"
OAUTH_TX_TTL_SECONDS = 600
DEFAULT_POST_AUTH_NEXT = "/research"
_MAX_NEXT_LENGTH = 512
_MAX_TX_COOKIE_LENGTH = 4096
_HTTP_TIMEOUT_SECONDS = 10.0


class OAuthFlowError(Exception):
    """Sanitized OAuth error mapped to a safe login redirect error code."""

    def __init__(self, code: str = "oauth_failed") -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class OAuthTransaction:
    state: str
    code_verifier: str
    nonce: str
    next_path: str
    exp: int


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    email_verified: bool
    name: str | None


def sanitize_next_path(raw: str | None) -> str:
    """Allow only safe relative paths; fall back to ``/research``."""

    if not raw:
        return DEFAULT_POST_AUTH_NEXT
    candidate = raw.strip()
    if (
        not candidate
        or len(candidate) > _MAX_NEXT_LENGTH
        or not candidate.startswith("/")
        or candidate.startswith("//")
        or "\\" in candidate
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate)
    ):
        return DEFAULT_POST_AUTH_NEXT
    parsed = urlsplit(candidate)
    if (
        parsed.scheme
        or parsed.netloc
        or not parsed.path.startswith("/")
        or parsed.path.startswith("//")
    ):
        return DEFAULT_POST_AUTH_NEXT
    return candidate


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def pkce_challenge_s256(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return _b64url_encode(digest)


def _signing_key(settings: Settings) -> bytes:
    secret = settings.session_secret.get_secret_value()
    if secret:
        return hashlib.sha256(b"axiom-oauth-tx-v1:" + secret.encode("utf-8")).digest()
    fallback = settings.google_client_secret.get_secret_value()
    if fallback:
        return hashlib.sha256(
            b"axiom-oauth-tx-fallback-v1:" + fallback.encode("utf-8")
        ).digest()
    raise OAuthFlowError("oauth_failed")


def create_oauth_transaction(
    *,
    next_path: str | None = None,
    now: float | None = None,
) -> OAuthTransaction:
    timestamp = int(time.time() if now is None else now)
    return OAuthTransaction(
        state=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(48),
        nonce=secrets.token_urlsafe(32),
        next_path=sanitize_next_path(next_path),
        exp=timestamp + OAUTH_TX_TTL_SECONDS,
    )


def sign_oauth_tx(tx: OAuthTransaction, settings: Settings | None = None) -> str:
    resolved = settings if settings is not None else get_settings()
    payload = json.dumps(
        {
            "state": tx.state,
            "code_verifier": tx.code_verifier,
            "nonce": tx.nonce,
            "next": tx.next_path,
            "exp": tx.exp,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    encoded_payload = _b64url_encode(payload)
    signature = hmac.new(
        _signing_key(resolved), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded_payload}.{_b64url_encode(signature)}"


def verify_oauth_tx(
    raw_cookie: str | None,
    settings: Settings | None = None,
    *,
    now: float | None = None,
) -> OAuthTransaction:
    if not raw_cookie or len(raw_cookie) > _MAX_TX_COOKIE_LENGTH:
        raise OAuthFlowError("oauth_failed")
    parts = raw_cookie.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise OAuthFlowError("oauth_failed")
    encoded_payload, encoded_sig = parts

    resolved = settings if settings is not None else get_settings()
    expected_sig = _b64url_encode(
        hmac.new(
            _signing_key(resolved), encoded_payload.encode("ascii"), hashlib.sha256
        ).digest()
    )
    if not hmac.compare_digest(encoded_sig, expected_sig):
        raise OAuthFlowError("oauth_failed")

    try:
        data = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise OAuthFlowError("oauth_failed") from exc

    if not isinstance(data, dict):
        raise OAuthFlowError("oauth_failed")

    state = data.get("state")
    code_verifier = data.get("code_verifier")
    nonce = data.get("nonce")
    next_path = data.get("next")
    exp = data.get("exp")
    if (
        not isinstance(state, str)
        or not state
        or not isinstance(code_verifier, str)
        or not code_verifier
        or not isinstance(nonce, str)
        or not nonce
        or not isinstance(next_path, str)
        or isinstance(exp, bool)
        or not isinstance(exp, int)
    ):
        raise OAuthFlowError("oauth_failed")

    current_time = int(time.time() if now is None else now)
    if exp <= current_time:
        raise OAuthFlowError("oauth_failed")

    return OAuthTransaction(
        state=state,
        code_verifier=code_verifier,
        nonce=nonce,
        next_path=sanitize_next_path(next_path),
        exp=exp,
    )


def set_oauth_tx_cookie(
    response: Response,
    tx: OAuthTransaction,
    settings: Settings | None = None,
) -> None:
    resolved = settings if settings is not None else get_settings()
    response.set_cookie(
        key=OAUTH_TX_COOKIE_NAME,
        value=sign_oauth_tx(tx, resolved),
        max_age=OAUTH_TX_TTL_SECONDS,
        path=OAUTH_TX_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=resolved.session_cookie_secure,
    )


def clear_oauth_tx_cookie(
    response: Response,
    settings: Settings | None = None,
) -> None:
    resolved = settings if settings is not None else get_settings()
    response.delete_cookie(
        key=OAUTH_TX_COOKIE_NAME,
        path=OAUTH_TX_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=resolved.session_cookie_secure,
    )


def google_redirect_uri(settings: Settings) -> str:
    return f"{settings.app_public_url}/api/auth/google/callback"


def build_google_authorize_url(
    tx: OAuthTransaction,
    settings: Settings,
) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": google_redirect_uri(settings),
        "response_type": "code",
        "scope": "openid email profile",
        "state": tx.state,
        "nonce": tx.nonce,
        "code_challenge": pkce_challenge_s256(tx.code_verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def build_oauth_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_HTTP_TIMEOUT_SECONDS)


def verify_id_token_claims(
    id_token: str,
    *,
    expected_client_id: str,
    expected_nonce: str,
    now: float | None = None,
) -> dict[str, object]:
    """Validate OIDC ID token claims received directly from Google's TLS token endpoint."""

    parts = id_token.split(".")
    if len(parts) != 3 or not parts[1]:
        raise OAuthFlowError("oauth_failed")
    try:
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise OAuthFlowError("oauth_failed") from exc
    if not isinstance(claims, dict):
        raise OAuthFlowError("oauth_failed")

    issuer = claims.get("iss")
    if issuer not in GOOGLE_VALID_ISSUERS:
        raise OAuthFlowError("oauth_failed")

    audience = claims.get("aud")
    if isinstance(audience, str):
        if not hmac.compare_digest(audience, expected_client_id):
            raise OAuthFlowError("oauth_failed")
    elif isinstance(audience, list):
        azp = claims.get("azp")
        if expected_client_id not in audience or azp != expected_client_id:
            raise OAuthFlowError("oauth_failed")
    else:
        raise OAuthFlowError("oauth_failed")

    exp = claims.get("exp")
    current_time = time.time() if now is None else now
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp <= current_time:
        raise OAuthFlowError("oauth_failed")

    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce):
        raise OAuthFlowError("oauth_failed")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise OAuthFlowError("oauth_failed")

    if claims.get("email_verified") is False:
        raise OAuthFlowError("email_unverified")

    return claims


async def fetch_google_identity(
    *,
    code: str,
    tx: OAuthTransaction,
    settings: Settings,
) -> GoogleIdentity:
    """Exchange the authorization code with PKCE verifier and fetch verified userinfo."""

    try:
        async with build_oauth_http_client() as client:
            token_resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": tx.code_verifier,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret.get_secret_value(),
                    "redirect_uri": google_redirect_uri(settings),
                },
                headers={"Accept": "application/json"},
            )
            if token_resp.status_code != 200:
                raise OAuthFlowError("oauth_failed")
            token_data = token_resp.json()
            if not isinstance(token_data, dict):
                raise OAuthFlowError("oauth_failed")
            access_token = token_data.get("access_token")
            id_token = token_data.get("id_token")
            if (
                not isinstance(access_token, str)
                or not access_token
                or not isinstance(id_token, str)
                or not id_token
            ):
                raise OAuthFlowError("oauth_failed")

            id_claims = verify_id_token_claims(
                id_token,
                expected_client_id=settings.google_client_id,
                expected_nonce=tx.nonce,
            )

            userinfo_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            if userinfo_resp.status_code != 200:
                raise OAuthFlowError("oauth_failed")
            profile = userinfo_resp.json()
    except OAuthFlowError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise OAuthFlowError("oauth_failed") from exc

    if not isinstance(profile, dict):
        raise OAuthFlowError("oauth_failed")

    sub = profile.get("sub")
    if (
        not isinstance(sub, str)
        or not sub.strip()
        or not hmac.compare_digest(sub, str(id_claims["sub"]))
    ):
        raise OAuthFlowError("oauth_failed")

    if profile.get("email_verified") is not True:
        raise OAuthFlowError("email_unverified")

    raw_email = profile.get("email")
    if not isinstance(raw_email, str):
        raise OAuthFlowError("oauth_failed")
    try:
        email = normalize_email(raw_email)
    except ValueError as exc:
        raise OAuthFlowError("oauth_failed") from exc

    raw_name = profile.get("name")
    name: str | None = None
    if isinstance(raw_name, str):
        cleaned = raw_name.strip()[:120]
        if cleaned:
            name = cleaned

    return GoogleIdentity(
        subject=sub,
        email=email,
        email_verified=True,
        name=name,
    )


async def resolve_or_create_google_user(
    db: AsyncSession,
    identity: GoogleIdentity,
) -> User:
    """Resolve an existing Google account, safely link by verified email, or create a user."""

    if not identity.email_verified:
        raise OAuthFlowError("email_unverified")

    now = datetime.now(timezone.utc)

    existing_oauth = await db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.provider == GOOGLE_PROVIDER,
            OAuthAccount.provider_subject == identity.subject,
        )
    )
    if existing_oauth is not None:
        user = await db.get(User, existing_oauth.user_id)
        if user is None or not user.is_active:
            raise OAuthFlowError("oauth_failed")
        changed = False
        if existing_oauth.email != identity.email:
            existing_oauth.email = identity.email
            changed = True
        if user.email_verified_at is None:
            user.email_verified_at = now
            user.updated_at = now
            changed = True
        if not user.name and identity.name:
            user.name = identity.name
            user.updated_at = now
            changed = True
        if changed:
            await db.commit()
        return user

    user = await db.scalar(select(User).where(User.email == identity.email))
    if user is not None:
        if not user.is_active:
            raise OAuthFlowError("oauth_failed")

        conflicting_oauth = await db.scalar(
            select(OAuthAccount).where(
                OAuthAccount.user_id == user.id,
                OAuthAccount.provider == GOOGLE_PROVIDER,
            )
        )
        if conflicting_oauth is not None:
            raise OAuthFlowError("oauth_failed")

        if user.email_verified_at is None and user.password_hash is not None:
            # Neutralize unverified pre-signup accounts to prevent pre-hijacking.
            user.password_hash = None
            user.password_changed_at = None
            user.email_verified_at = now
            if identity.name:
                user.name = identity.name
            user.updated_at = now
            await revoke_user_sessions(db, user.id, commit=False)
        else:
            if user.email_verified_at is None:
                user.email_verified_at = now
            if not user.name and identity.name:
                user.name = identity.name
            user.updated_at = now

        db.add(
            OAuthAccount(
                id=uuid.uuid4(),
                user_id=user.id,
                provider=GOOGLE_PROVIDER,
                provider_subject=identity.subject,
                email=identity.email,
                created_at=now,
            )
        )
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise OAuthFlowError("oauth_failed") from exc
        return user

    new_user = User(
        id=uuid.uuid4(),
        email=identity.email,
        name=identity.name,
        password_hash=None,
        role="user",
        is_active=True,
        email_verified_at=now,
        password_changed_at=None,
        created_at=now,
        updated_at=now,
    )
    db.add(new_user)
    try:
        await db.flush()
        db.add(
            OAuthAccount(
                id=uuid.uuid4(),
                user_id=new_user.id,
                provider=GOOGLE_PROVIDER,
                provider_subject=identity.subject,
                email=identity.email,
                created_at=now,
            )
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise OAuthFlowError("oauth_failed") from exc
    return new_user
