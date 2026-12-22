"""User-owned saved guardrail & run configuration profiles."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.auth.dependencies import require_user
from app.core.config import get_settings
from app.core.security import normalize_domains
from app.domain.schemas import SupportedModel
from app.guardrails.framing import sanitize_secondary_input
from app.guardrails.service import record_secondary_input_rejection
from app.persistence.models import GuardrailProfile, User
from app.persistence.session import get_sessionmaker

router = APIRouter(prefix="/api/profiles")

_NO_STORE = {"Cache-Control": "no-store"}
_MAX_PROFILES_PER_USER = 50


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_name(value: str) -> str:
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        raise ValueError("Profile name cannot be empty.")
    if len(cleaned) > 80:
        raise ValueError("Profile name must be at most 80 characters.")
    return cleaned


def _clean_optional_text(value: str | None, *, max_len: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise ValueError(f"Value must be at most {max_len} characters.")
    return cleaned


class CreateGuardrailProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)
    allowed_domains: list[str] = Field(default_factory=list, alias="allowedDomains")
    blocked_domains: list[str] = Field(default_factory=list, alias="blockedDomains")
    default_depth: Literal["survey", "standard", "deep"] | None = Field(
        default=None, alias="defaultDepth"
    )
    default_sources: Literal["open-web", "primary", "mixed"] | None = Field(
        default=None, alias="defaultSources"
    )
    default_budget: Literal["tight", "standard", "extended"] | None = Field(
        default=None, alias="defaultBudget"
    )
    default_model: SupportedModel | None = Field(default=None, alias="defaultModel")
    require_plan_approval: bool | None = Field(
        default=None, alias="requirePlanApproval"
    )
    synthesis_guidance: str | None = Field(
        default=None, alias="synthesisGuidance", max_length=1500
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_len=240)

    @field_validator("allowed_domains", "blocked_domains")
    @classmethod
    def validate_domains(cls, value: list[str]) -> list[str]:
        return normalize_domains(value)

    @field_validator("synthesis_guidance")
    @classmethod
    def validate_guidance(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_len=1500)


class UpdateGuardrailProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)
    allowed_domains: list[str] | None = Field(default=None, alias="allowedDomains")
    blocked_domains: list[str] | None = Field(default=None, alias="blockedDomains")
    default_depth: Literal["survey", "standard", "deep"] | None = Field(
        default=None, alias="defaultDepth"
    )
    default_sources: Literal["open-web", "primary", "mixed"] | None = Field(
        default=None, alias="defaultSources"
    )
    default_budget: Literal["tight", "standard", "extended"] | None = Field(
        default=None, alias="defaultBudget"
    )
    default_model: SupportedModel | None = Field(default=None, alias="defaultModel")
    require_plan_approval: bool | None = Field(
        default=None, alias="requirePlanApproval"
    )
    synthesis_guidance: str | None = Field(
        default=None, alias="synthesisGuidance", max_length=1500
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_len=240)

    @field_validator("allowed_domains", "blocked_domains")
    @classmethod
    def validate_domains(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_domains(value)

    @field_validator("synthesis_guidance")
    @classmethod
    def validate_guidance(cls, value: str | None) -> str | None:
        return _clean_optional_text(value, max_len=1500)


def present_profile(row: GuardrailProfile) -> dict[str, object]:
    return {
        "id": str(row.id),
        "name": row.name,
        "description": row.description,
        "allowedDomains": list(row.allowed_domains or []),
        "blockedDomains": list(row.blocked_domains or []),
        "defaultDepth": row.default_depth,
        "defaultSources": row.default_sources,
        "defaultBudget": row.default_budget,
        "defaultModel": row.default_model,
        "requirePlanApproval": row.require_plan_approval,
        "synthesisGuidance": row.synthesis_guidance,
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }


async def get_db() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as db:
        yield db


def _parse_profile_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ApiError(404, "not_found", "Guardrail profile not found.") from exc


async def _guard_guidance(value: str | None, *, user: User) -> str | None:
    if value is None:
        return None
    try:
        sanitized = sanitize_secondary_input(value, field_name="synthesis guidance")
    except ApiError as exc:
        if exc.code == "prompt_rejected":
            await record_secondary_input_rejection(
                value,
                field_name="synthesis guidance",
                user=user,
                settings=get_settings(),
                persist_audit=True,
            )
        raise
    return sanitized or None


async def _get_owned_profile(
    db: AsyncSession, profile_id: uuid.UUID, user: User
) -> GuardrailProfile:
    row = await db.scalar(
        select(GuardrailProfile).where(
            GuardrailProfile.id == profile_id,
            GuardrailProfile.user_id == user.id,
        )
    )
    if row is None:
        raise ApiError(404, "not_found", "Guardrail profile not found.")
    return row


@router.get("")
async def list_profiles(
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    rows = (
        await db.scalars(
            select(GuardrailProfile)
            .where(GuardrailProfile.user_id == user.id)
            .order_by(GuardrailProfile.updated_at.desc(), GuardrailProfile.name.asc())
        )
    ).all()
    return JSONResponse(
        content={"profiles": [present_profile(row) for row in rows]},
        headers=_NO_STORE,
    )


@router.post("")
async def create_profile(
    body: CreateGuardrailProfileBody,
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    safe_guidance = await _guard_guidance(body.synthesis_guidance, user=user)
    existing_count = await db.scalar(
        select(func.count(GuardrailProfile.id)).where(
            GuardrailProfile.user_id == user.id
        )
    )
    if (existing_count or 0) >= _MAX_PROFILES_PER_USER:
        raise ApiError(
            422,
            "validation_error",
            f"You can save at most {_MAX_PROFILES_PER_USER} guardrail profiles.",
        )

    now = _now()
    row = GuardrailProfile(
        id=uuid.uuid4(),
        user_id=user.id,
        name=body.name,
        name_normalized=body.name.lower(),
        description=body.description,
        allowed_domains=list(body.allowed_domains),
        blocked_domains=list(body.blocked_domains),
        default_depth=body.default_depth,
        default_sources=body.default_sources,
        default_budget=body.default_budget,
        default_model=body.default_model,
        require_plan_approval=body.require_plan_approval,
        synthesis_guidance=safe_guidance,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ApiError(
            409,
            "conflict",
            "A guardrail profile with that name already exists.",
        ) from exc

    return JSONResponse(
        status_code=201,
        content=present_profile(row),
        headers=_NO_STORE,
    )


@router.get("/{profile_id}")
async def read_profile(
    profile_id: str,
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    parsed = _parse_profile_id(profile_id)
    row = await _get_owned_profile(db, parsed, user)
    return JSONResponse(content=present_profile(row), headers=_NO_STORE)


@router.patch("/{profile_id}")
async def update_profile(
    profile_id: str,
    body: UpdateGuardrailProfileBody,
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    parsed = _parse_profile_id(profile_id)
    row = await _get_owned_profile(db, parsed, user)

    fields = body.model_fields_set
    if "name" in fields:
        if body.name is None:
            raise ApiError(422, "validation_error", "Profile name cannot be null.")
        row.name = body.name
        row.name_normalized = body.name.lower()
    if "description" in fields:
        row.description = body.description
    if "allowed_domains" in fields:
        row.allowed_domains = list(body.allowed_domains or [])
    if "blocked_domains" in fields:
        row.blocked_domains = list(body.blocked_domains or [])
    if "default_depth" in fields:
        row.default_depth = body.default_depth
    if "default_sources" in fields:
        row.default_sources = body.default_sources
    if "default_budget" in fields:
        row.default_budget = body.default_budget
    if "default_model" in fields:
        row.default_model = body.default_model
    if "require_plan_approval" in fields:
        row.require_plan_approval = body.require_plan_approval
    if "synthesis_guidance" in fields:
        row.synthesis_guidance = await _guard_guidance(
            body.synthesis_guidance, user=user
        )

    row.updated_at = _now()
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ApiError(
            409,
            "conflict",
            "A guardrail profile with that name already exists.",
        ) from exc

    return JSONResponse(content=present_profile(row), headers=_NO_STORE)


@router.delete("/{profile_id}")
async def delete_profile(
    profile_id: str,
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    parsed = _parse_profile_id(profile_id)
    row = await _get_owned_profile(db, parsed, user)
    await db.delete(row)
    await db.commit()
    return Response(status_code=204, headers=_NO_STORE)
