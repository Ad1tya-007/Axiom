"""Shared helpers for authenticating test HTTP clients with real users and sessions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from httpx import AsyncClient

from app.auth.passwords import hash_password
from app.auth.sessions import create_session
from app.core.config import get_settings
from app.persistence.models import User
from app.persistence.session import get_sessionmaker

TEST_PASSWORD = "correct-horse-battery-staple"


async def create_test_user_and_session(
    *,
    role: str = "user",
    email: str | None = None,
    password: str | None = TEST_PASSWORD,
    name: str = "Test User",
    is_active: bool = True,
    verified: bool = True,
) -> tuple[User, str]:
    now = datetime.now(timezone.utc)
    resolved_email = (email or f"test-{role}-{uuid.uuid4().hex[:12]}@example.test").lower()
    password_hash = await hash_password(password) if password is not None else None
    user = User(
        id=uuid.uuid4(),
        email=resolved_email,
        name=name,
        password_hash=password_hash,
        role=role,
        is_active=is_active,
        email_verified_at=now if verified else None,
        password_changed_at=now if password_hash is not None else None,
        created_at=now,
        updated_at=now,
    )
    maker = get_sessionmaker()
    async with maker() as db:
        db.add(user)
        await db.commit()
        _session, raw_token = await create_session(db, user_id=user.id)
    return user, raw_token


async def authenticate_client(
    client: AsyncClient,
    *,
    role: str = "admin",
    email: str | None = None,
    password: str = TEST_PASSWORD,
) -> User:
    user, raw_token = await create_test_user_and_session(
        role=role,
        email=email,
        password=password,
    )
    client.cookies.set(get_settings().session_cookie_name, raw_token)
    return user
