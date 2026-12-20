"""FastAPI dependencies for authentication, RBAC, and run ownership."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.api.errors import ApiError
from app.auth.sessions import resolve_session, verify_csrf_origin
from app.core.config import get_settings
from app.persistence.models import ResearchRun, User, UserSession
from app.persistence.session import get_sessionmaker


@dataclass(frozen=True)
class AuthenticatedContext:
    user: User
    session: UserSession


async def get_optional_auth(request: Request) -> AuthenticatedContext | None:
    """Resolve the active session cookie in its own isolated DB session."""

    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        return None
    maker = get_sessionmaker()
    async with maker() as db:
        resolved = await resolve_session(db, raw_token)
    if resolved is None:
        return None
    user_session, user = resolved
    return AuthenticatedContext(user=user, session=user_session)


async def get_optional_user(
    auth: Annotated[AuthenticatedContext | None, Depends(get_optional_auth)],
) -> User | None:
    return auth.user if auth is not None else None


async def require_auth(
    request: Request,
    auth: Annotated[AuthenticatedContext | None, Depends(get_optional_auth)],
) -> AuthenticatedContext:
    if auth is None:
        raise ApiError(401, "unauthorized", "Authentication required.")
    verify_csrf_origin(request, get_settings())
    return auth


async def require_user(
    auth: Annotated[AuthenticatedContext, Depends(require_auth)],
) -> User:
    return auth.user


async def require_admin(
    user: Annotated[User, Depends(require_user)],
) -> User:
    if user.role != "admin":
        raise ApiError(403, "forbidden", "Administrator access required.")
    return user


def authorize_run(run: ResearchRun, user: User) -> ResearchRun:
    """Allow owners and admins; return 404 to non-owners to avoid IDOR leaks."""

    if user.role == "admin" or run.user_id == user.id:
        return run
    raise ApiError(404, "not_found", "Run not found.")
