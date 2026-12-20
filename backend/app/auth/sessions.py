"""Server-side revocable sessions, cookies, CSRF origin validation, and SSE tickets."""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.core.config import Settings, get_settings
from app.persistence.models import SseTicket, User, UserSession

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_LAST_SEEN_REFRESH_SECONDS = 300
DEFAULT_SSE_TICKET_TTL_SECONDS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return None


def set_session_cookie(
    response: Response,
    raw_token: str,
    settings: Settings | None = None,
) -> None:
    resolved = settings if settings is not None else get_settings()
    response.set_cookie(
        key=resolved.session_cookie_name,
        value=raw_token,
        max_age=resolved.session_ttl_days * 86400,
        path="/",
        httponly=True,
        samesite="lax",
        secure=resolved.session_cookie_secure,
    )


def clear_session_cookie(
    response: Response,
    settings: Settings | None = None,
) -> None:
    resolved = settings if settings is not None else get_settings()
    response.delete_cookie(
        key=resolved.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=resolved.session_cookie_secure,
    )


async def create_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    request: Request | None = None,
    settings: Settings | None = None,
) -> tuple[UserSession, str]:
    resolved = settings if settings is not None else get_settings()
    now = _now()
    raw_token = generate_opaque_token()
    user_agent = None
    ip_addr = None
    if request is not None:
        raw_ua = request.headers.get("user-agent", "").strip()
        user_agent = raw_ua[:256] if raw_ua else None
        ip_addr = client_ip(request)
    row = UserSession(
        id=uuid.uuid4(),
        user_id=user_id,
        token_hash=hash_token(raw_token),
        created_at=now,
        expires_at=now + timedelta(days=resolved.session_ttl_days),
        last_seen_at=now,
        revoked_at=None,
        user_agent=user_agent,
        ip_address=ip_addr,
    )
    db.add(row)
    await db.commit()
    return row, raw_token


async def resolve_session(
    db: AsyncSession,
    raw_token: str | None,
) -> tuple[UserSession, User] | None:
    if not raw_token or len(raw_token) > 256:
        return None
    now = _now()
    token_hash = hash_token(raw_token)
    statement = (
        select(UserSession, User)
        .join(User, UserSession.user_id == User.id)
        .where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            User.is_active.is_(True),
        )
    )
    row = (await db.execute(statement)).first()
    if row is None:
        return None
    user_session, user = row
    if (now - user_session.last_seen_at).total_seconds() >= _LAST_SEEN_REFRESH_SECONDS:
        user_session.last_seen_at = now
        await db.commit()
    return user_session, user


async def revoke_session_by_id(db: AsyncSession, session_id: uuid.UUID) -> None:
    now = _now()
    await db.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()


async def revoke_user_sessions(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    except_session_id: uuid.UUID | None = None,
    commit: bool = True,
) -> int:
    now = _now()
    statement = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    if except_session_id is not None:
        statement = statement.where(UserSession.id != except_session_id)
    result = await db.execute(statement)
    if commit:
        await db.commit()
    return int(result.rowcount or 0)


async def create_sse_ticket(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    run_id: uuid.UUID,
    ttl_seconds: int = DEFAULT_SSE_TICKET_TTL_SECONDS,
) -> tuple[str, int]:
    now = _now()
    raw_ticket = generate_opaque_token()
    row = SseTicket(
        id=uuid.uuid4(),
        user_id=user_id,
        run_id=run_id,
        token_hash=hash_token(raw_ticket),
        expires_at=now + timedelta(seconds=ttl_seconds),
        used_at=None,
        created_at=now,
    )
    db.add(row)
    await db.commit()
    return raw_ticket, ttl_seconds


async def consume_sse_ticket(
    db: AsyncSession,
    *,
    raw_ticket: str,
    run_id: uuid.UUID,
) -> User | None:
    if not raw_ticket or len(raw_ticket) > 256:
        return None
    now = _now()
    token_hash = hash_token(raw_ticket)
    result = await db.execute(
        update(SseTicket)
        .where(
            SseTicket.token_hash == token_hash,
            SseTicket.run_id == run_id,
            SseTicket.used_at.is_(None),
            SseTicket.expires_at > now,
        )
        .values(used_at=now)
        .returning(SseTicket.user_id)
    )
    user_id = result.scalar_one_or_none()
    if user_id is None:
        await db.commit()
        return None
    user = await db.get(User, user_id)
    await db.commit()
    if user is None or not user.is_active:
        return None
    return user


def _extract_origin(raw_url: str) -> str | None:
    parsed = urlsplit(raw_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def verify_csrf_origin(request: Request, settings: Settings | None = None) -> None:
    """Defense-in-depth Origin/Referer check for cookie-authenticated mutations."""

    if request.method.upper() not in _MUTATING_METHODS:
        return
    raw_origin = request.headers.get("origin", "").strip()
    raw_referer = request.headers.get("referer", "").strip()
    if not raw_origin and not raw_referer:
        return
    candidate = _extract_origin(raw_origin) if raw_origin else _extract_origin(raw_referer)
    if candidate is None:
        raise ApiError(403, "csrf_failed", "Cross-site request rejected.")

    resolved = settings if settings is not None else get_settings()
    allowed: set[str] = set()
    public_origin = _extract_origin(resolved.app_public_url)
    if public_origin:
        allowed.add(public_origin)
    for origin in resolved.cors_origins:
        parsed = _extract_origin(origin)
        if parsed:
            allowed.add(parsed)
    host = request.headers.get("host", "").strip().lower()
    if host:
        allowed.add(f"http://{host}")
        allowed.add(f"https://{host}")
    if candidate in allowed:
        return
    if resolved.cors_origin_regex:
        try:
            if re.fullmatch(resolved.cors_origin_regex, candidate):
                return
        except re.error:
            pass
    raise ApiError(403, "csrf_failed", "Cross-site request rejected.")
