"""Idempotent environment-driven admin bootstrap (never stores secrets in code)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.passwords import hash_password, normalize_email, validate_password
from app.auth.sessions import revoke_user_sessions
from app.core.config import Settings, get_settings
from app.persistence.models import User

_LOGGER_NAME = "axiom.auth"


def _emit_seed_event(status: str) -> None:
    logger = logging.getLogger(_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    logger.info(
        json.dumps({"event": "auth.admin_seed", "status": status}, sort_keys=True)
    )


async def ensure_seeded_admin(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings | None = None,
) -> str:
    """Create or ensure the configured admin account exists.

    Returns one of: ``skipped``, ``created``, ``exists``, ``updated``.
    Never overwrites an existing user's password unless
    ``ADMIN_SEED_RESET_PASSWORD=true`` is explicitly set.
    """

    resolved = settings if settings is not None else get_settings()
    raw_email = resolved.admin_seed_email.strip()
    raw_password = resolved.admin_seed_password.get_secret_value()
    if not raw_email or not raw_password:
        return "skipped"

    email = normalize_email(raw_email)
    validate_password(raw_password)
    name = resolved.admin_seed_name.strip()[:120] or "Admin"
    now = datetime.now(timezone.utc)

    async with maker() as db:
        existing = await db.scalar(select(User).where(User.email == email))
        if existing is None:
            password_hash = await hash_password(raw_password)
            user = User(
                id=uuid.uuid4(),
                email=email,
                name=name,
                password_hash=password_hash,
                role="admin",
                is_active=True,
                email_verified_at=now,
                password_changed_at=now,
                created_at=now,
                updated_at=now,
            )
            db.add(user)
            await db.commit()
            _emit_seed_event("created")
            return "created"

        changed = False
        if existing.role != "admin":
            existing.role = "admin"
            changed = True
        if not existing.is_active:
            existing.is_active = True
            changed = True
        if existing.email_verified_at is None:
            existing.email_verified_at = now
            changed = True
        if not existing.name and name:
            existing.name = name
            changed = True
        if resolved.admin_seed_reset_password:
            existing.password_hash = await hash_password(raw_password)
            existing.password_changed_at = now
            await revoke_user_sessions(db, existing.id, commit=False)
            changed = True

        if changed:
            existing.updated_at = now
            await db.commit()
            _emit_seed_event("updated")
            return "updated"

        _emit_seed_event("exists")
        return "exists"
