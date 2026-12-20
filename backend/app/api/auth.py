"""Authentication endpoints: session, signup, login, logout, password rotation, OAuth, and reset."""

from __future__ import annotations

import hmac
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.auth.dependencies import (
    AuthenticatedContext,
    get_optional_auth,
    require_auth,
    require_user,
)
from app.auth.email import EmailDeliveryError, send_password_reset_email
from app.auth.oauth import (
    OAUTH_TX_COOKIE_NAME,
    OAuthFlowError,
    build_google_authorize_url,
    clear_oauth_tx_cookie,
    create_oauth_transaction,
    fetch_google_identity,
    resolve_or_create_google_user,
    set_oauth_tx_cookie,
    verify_oauth_tx,
)
from app.auth.passwords import (
    hash_password,
    normalize_email,
    validate_password,
    verify_password,
)
from app.auth.rate_limit import auth_rate_limiter
from app.auth.sessions import (
    clear_session_cookie,
    client_ip,
    create_session,
    generate_opaque_token,
    hash_token,
    revoke_session_by_id,
    revoke_user_sessions,
    set_session_cookie,
    verify_csrf_origin,
)
from app.core.config import Settings, get_settings
from app.persistence.models import OAuthAccount, PasswordResetToken, User
from app.persistence.session import get_sessionmaker

router = APIRouter(prefix="/api/auth")

_LOGGER = logging.getLogger("axiom.auth")
_NO_STORE = {"Cache-Control": "no-store"}
_SIGNUP_IP_LIMIT = 30
_SIGNUP_WINDOW_SECONDS = 900
_LOGIN_IP_LIMIT = 40
_LOGIN_EMAIL_LIMIT = 12
_LOGIN_WINDOW_SECONDS = 300
_OAUTH_IP_LIMIT = 30
_OAUTH_WINDOW_SECONDS = 900
_FORGOT_IP_LIMIT = 5
_FORGOT_WINDOW_SECONDS = 900
_FORGOT_COOLDOWN_SECONDS = 60
_RESET_IP_LIMIT = 20
_RESET_WINDOW_SECONDS = 900
_RESET_TOKEN_TTL_MINUTES = 30
FORGOT_PASSWORD_MESSAGE = (
    "If an account exists for that email, a password reset link has been sent."
)


class SignupBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    name: str | None = Field(default=None, max_length=120)


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    current_password: str | None = Field(
        default=None,
        alias="currentPassword",
        max_length=1024,
    )
    new_password: str = Field(
        alias="newPassword",
        min_length=1,
        max_length=1024,
    )


class ForgotPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    email: str = Field(min_length=1, max_length=320)


class ResetPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    token: str = Field(min_length=1, max_length=512)
    new_password: str = Field(
        alias="newPassword",
        min_length=1,
        max_length=1024,
    )


async def get_db() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as db:
        yield db


def _enforce_rate_limit(key: str, *, limit: int, window_seconds: int) -> None:
    allowed, retry_after = auth_rate_limiter.check_and_record(
        key, limit=limit, window_seconds=window_seconds
    )
    if not allowed:
        raise ApiError(
            429,
            "rate_limited",
            f"Too many authentication attempts. Try again in {retry_after} seconds.",
        )


async def _present_user(db: AsyncSession, user: User) -> dict[str, object]:
    oauth_providers = list(
        (
            await db.scalars(
                select(OAuthAccount.provider)
                .where(OAuthAccount.user_id == user.id)
                .order_by(OAuthAccount.provider.asc())
            )
        ).all()
    )
    providers: list[str] = []
    if user.password_hash is not None:
        providers.append("password")
    for provider in oauth_providers:
        if provider not in providers:
            providers.append(provider)
    return {
        "id": str(user.id),
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "hasPassword": user.password_hash is not None,
        "providers": providers,
        "createdAt": user.created_at.isoformat(),
    }


@router.get("/session")
async def get_session_status(
    auth: Annotated[AuthenticatedContext | None, Depends(get_optional_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    settings = get_settings()
    if auth is None:
        return JSONResponse(
            content={
                "authenticated": False,
                "user": None,
                "googleOAuthEnabled": settings.google_oauth_enabled,
            },
            headers=_NO_STORE,
        )
    return JSONResponse(
        content={
            "authenticated": True,
            "user": await _present_user(db, auth.user),
            "googleOAuthEnabled": settings.google_oauth_enabled,
        },
        headers=_NO_STORE,
    )


@router.get("/me")
async def read_me(
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    return JSONResponse(
        content={"user": await _present_user(db, user)},
        headers=_NO_STORE,
    )


@router.post("/signup")
async def signup(
    body: SignupBody,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    ip = client_ip(request) or "unknown"
    _enforce_rate_limit(
        f"signup:ip:{ip}", limit=_SIGNUP_IP_LIMIT, window_seconds=_SIGNUP_WINDOW_SECONDS
    )
    try:
        email = normalize_email(body.email)
        validate_password(body.password)
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc

    clean_name = body.name.strip() if body.name is not None else None
    if clean_name == "":
        clean_name = None

    existing = await db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise ApiError(409, "email_taken", "An account with that email already exists.")

    now = datetime.now(timezone.utc)
    password_hash = await hash_password(body.password)
    user = User(
        id=uuid.uuid4(),
        email=email,
        name=clean_name,
        password_hash=password_hash,
        role="user",
        is_active=True,
        email_verified_at=None,
        password_changed_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ApiError(
            409, "email_taken", "An account with that email already exists."
        ) from exc

    settings = get_settings()
    _user_session, raw_token = await create_session(
        db, user_id=user.id, request=request, settings=settings
    )
    response = JSONResponse(
        status_code=201,
        content={"user": await _present_user(db, user)},
        headers=_NO_STORE,
    )
    set_session_cookie(response, raw_token, settings)
    return response


@router.post("/login")
async def login(
    body: LoginBody,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    ip = client_ip(request) or "unknown"
    _enforce_rate_limit(
        f"login:ip:{ip}", limit=_LOGIN_IP_LIMIT, window_seconds=_LOGIN_WINDOW_SECONDS
    )
    try:
        email = normalize_email(body.email)
    except ValueError:
        await verify_password(body.password, None)
        raise ApiError(401, "invalid_credentials", "Invalid email or password.")

    _enforce_rate_limit(
        f"login:email:{email}",
        limit=_LOGIN_EMAIL_LIMIT,
        window_seconds=_LOGIN_WINDOW_SECONDS,
    )

    user = await db.scalar(select(User).where(User.email == email))
    valid = await verify_password(
        body.password, user.password_hash if user is not None else None
    )
    if user is None or not user.is_active or not valid:
        raise ApiError(401, "invalid_credentials", "Invalid email or password.")

    settings = get_settings()
    _user_session, raw_token = await create_session(
        db, user_id=user.id, request=request, settings=settings
    )
    response = JSONResponse(
        status_code=200,
        content={"user": await _present_user(db, user)},
        headers=_NO_STORE,
    )
    set_session_cookie(response, raw_token, settings)
    return response


@router.post("/logout")
async def logout(
    request: Request,
    auth: Annotated[AuthenticatedContext | None, Depends(get_optional_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    settings = get_settings()
    if auth is not None:
        verify_csrf_origin(request, settings)
        await revoke_session_by_id(db, auth.session.id)
    response = JSONResponse(status_code=200, content={"ok": True}, headers=_NO_STORE)
    clear_session_cookie(response, settings)
    return response


@router.post("/change-password")
async def change_password(
    body: ChangePasswordBody,
    request: Request,
    auth: Annotated[AuthenticatedContext, Depends(require_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    try:
        validate_password(body.new_password)
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc

    user = await db.get(User, auth.user.id)
    if user is None or not user.is_active:
        raise ApiError(401, "unauthorized", "Authentication required.")

    if user.password_hash is not None:
        if not body.current_password:
            raise ApiError(400, "invalid_password", "Current password is required.")
        if not await verify_password(body.current_password, user.password_hash):
            raise ApiError(400, "invalid_password", "Current password is incorrect.")

    now = datetime.now(timezone.utc)
    user.password_hash = await hash_password(body.new_password)
    user.password_changed_at = now
    user.updated_at = now
    await revoke_user_sessions(db, user.id, commit=False)
    await db.commit()

    settings = get_settings()
    _new_session, raw_token = await create_session(
        db, user_id=user.id, request=request, settings=settings
    )
    response = JSONResponse(status_code=200, content={"ok": True}, headers=_NO_STORE)
    set_session_cookie(response, raw_token, settings)
    return response


def _oauth_error_redirect(error_code: str, settings: Settings) -> RedirectResponse:
    response = RedirectResponse(
        url=f"/login?error={error_code}",
        status_code=302,
        headers=_NO_STORE,
    )
    clear_oauth_tx_cookie(response, settings)
    return response


@router.get("/google/start")
async def google_oauth_start(
    request: Request,
    next: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    if not settings.google_oauth_enabled:
        raise ApiError(
            503,
            "google_oauth_disabled",
            "Google sign-in is not configured.",
        )

    ip = client_ip(request) or "unknown"
    _enforce_rate_limit(
        f"oauth_start:ip:{ip}",
        limit=_OAUTH_IP_LIMIT,
        window_seconds=_OAUTH_WINDOW_SECONDS,
    )

    tx = create_oauth_transaction(next_path=next)
    authorize_url = build_google_authorize_url(tx, settings)
    response = RedirectResponse(
        url=authorize_url,
        status_code=302,
        headers=_NO_STORE,
    )
    set_oauth_tx_cookie(response, tx, settings)
    return response


@router.get("/google/callback")
async def google_oauth_callback(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    if not settings.google_oauth_enabled:
        raise ApiError(
            503,
            "google_oauth_disabled",
            "Google sign-in is not configured.",
        )

    ip = client_ip(request) or "unknown"
    _enforce_rate_limit(
        f"oauth_callback:ip:{ip}",
        limit=_OAUTH_IP_LIMIT,
        window_seconds=_OAUTH_WINDOW_SECONDS,
    )

    raw_tx = request.cookies.get(OAUTH_TX_COOKIE_NAME)
    if error or not code or not state or not raw_tx:
        return _oauth_error_redirect("oauth_failed", settings)

    try:
        tx = verify_oauth_tx(raw_tx, settings)
        if not hmac.compare_digest(tx.state, state):
            raise OAuthFlowError("oauth_failed")
        identity = await fetch_google_identity(code=code, tx=tx, settings=settings)
        user = await resolve_or_create_google_user(db, identity)
    except OAuthFlowError as exc:
        return _oauth_error_redirect(exc.code, settings)

    _user_session, raw_token = await create_session(
        db, user_id=user.id, request=request, settings=settings
    )
    response = RedirectResponse(
        url=tx.next_path,
        status_code=302,
        headers=_NO_STORE,
    )
    clear_oauth_tx_cookie(response, settings)
    set_session_cookie(response, raw_token, settings)
    return response


@router.post("/forgot-password")
async def forgot_password(
    body: ForgotPasswordBody,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    ip = client_ip(request) or "unknown"
    _enforce_rate_limit(
        f"forgot:ip:{ip}",
        limit=_FORGOT_IP_LIMIT,
        window_seconds=_FORGOT_WINDOW_SECONDS,
    )

    non_enumerating = JSONResponse(
        status_code=200,
        content={"message": FORGOT_PASSWORD_MESSAGE},
        headers=_NO_STORE,
    )

    try:
        email = normalize_email(body.email)
    except ValueError:
        return non_enumerating

    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active:
        return non_enumerating

    now = datetime.now(timezone.utc)
    latest_created_at = await db.scalar(
        select(PasswordResetToken.created_at)
        .where(PasswordResetToken.user_id == user.id)
        .order_by(PasswordResetToken.created_at.desc())
        .limit(1)
    )
    if (
        latest_created_at is not None
        and (now - latest_created_at).total_seconds() < _FORGOT_COOLDOWN_SECONDS
    ):
        return non_enumerating

    await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )

    raw_token = generate_opaque_token()
    db.add(
        PasswordResetToken(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(minutes=_RESET_TOKEN_TTL_MINUTES),
            used_at=None,
            created_at=now,
        )
    )
    await db.commit()

    settings = get_settings()
    reset_url = f"{settings.app_public_url}/reset-password?token={raw_token}"
    try:
        await send_password_reset_email(
            to_email=user.email,
            reset_url=reset_url,
            settings=settings,
        )
    except EmailDeliveryError:
        _LOGGER.warning(
            json.dumps(
                {"event": "auth.password_reset_email", "status": "delivery_failed"},
                sort_keys=True,
            )
        )

    return non_enumerating


@router.post("/reset-password")
async def reset_password(
    body: ResetPasswordBody,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    ip = client_ip(request) or "unknown"
    _enforce_rate_limit(
        f"reset:ip:{ip}",
        limit=_RESET_IP_LIMIT,
        window_seconds=_RESET_WINDOW_SECONDS,
    )

    try:
        validate_password(body.new_password)
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc

    raw_token = body.token.strip()
    if not raw_token or len(raw_token) > 256:
        raise ApiError(
            400,
            "invalid_reset_token",
            "Reset link is invalid or has expired.",
        )

    new_hash = await hash_password(body.new_password)
    now = datetime.now(timezone.utc)
    token_hash = hash_token(raw_token)

    result = await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(PasswordResetToken.user_id)
    )
    user_id = result.scalar_one_or_none()
    if user_id is None:
        await db.rollback()
        raise ApiError(
            400,
            "invalid_reset_token",
            "Reset link is invalid or has expired.",
        )

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        await db.rollback()
        raise ApiError(
            400,
            "invalid_reset_token",
            "Reset link is invalid or has expired.",
        )

    user.password_hash = new_hash
    user.password_changed_at = now
    user.updated_at = now
    if user.email_verified_at is None:
        user.email_verified_at = now
    await revoke_user_sessions(db, user.id, commit=False)
    await db.commit()

    settings = get_settings()
    response = JSONResponse(status_code=200, content={"ok": True}, headers=_NO_STORE)
    clear_session_cookie(response, settings)
    return response
