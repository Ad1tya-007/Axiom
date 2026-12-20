"""Stripe billing endpoints: plans catalog, summary, Checkout, sync, Portal, and signed webhook."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.auth.dependencies import require_user
from app.billing.plans import present_billing_catalog
from app.billing.service import (
    create_checkout,
    create_portal,
    get_billing_summary,
    sync_checkout_session,
)
from app.billing.stripe_client import get_stripe_gateway
from app.billing.webhooks import process_stripe_webhook
from app.core.config import get_settings
from app.persistence.models import User
from app.persistence.session import get_sessionmaker

router = APIRouter(prefix="/api/billing")

_NO_STORE = {"Cache-Control": "no-store"}


class CheckoutBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    kind: Literal["subscription", "pack"] = "subscription"
    plan: Literal["pro"] | None = None
    interval: Literal["month", "year"] | None = None
    pack_code: Literal["pack_small", "pack_large"] | None = Field(
        default=None,
        alias="packCode",
    )


class CheckoutSyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    session_id: str = Field(alias="sessionId", min_length=4, max_length=128)


async def get_db() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as db:
        yield db


@router.get("/plans")
async def read_billing_plans() -> JSONResponse:
    settings = get_settings()
    return JSONResponse(
        content=present_billing_catalog(settings),
        headers=_NO_STORE,
    )


@router.get("/summary")
async def read_billing_summary(
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    settings = get_settings()
    summary = await get_billing_summary(db, user=user, settings=settings)
    return JSONResponse(content=summary, headers=_NO_STORE)


@router.post("/checkout")
async def start_checkout(
    body: CheckoutBody,
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    settings = get_settings()
    gateway = get_stripe_gateway(settings)
    payload = await create_checkout(
        db,
        user=user,
        kind=body.kind,
        plan=body.plan,
        interval=body.interval,
        pack_code=body.pack_code,
        client_idempotency_key=idempotency_key,
        settings=settings,
        gateway=gateway,
    )
    return JSONResponse(status_code=200, content=payload, headers=_NO_STORE)


@router.post("/checkout/sync")
async def sync_checkout(
    body: CheckoutSyncBody,
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    settings = get_settings()
    gateway = get_stripe_gateway(settings)
    payload = await sync_checkout_session(
        db,
        user=user,
        session_id=body.session_id,
        settings=settings,
        gateway=gateway,
    )
    return JSONResponse(status_code=200, content=payload, headers=_NO_STORE)


@router.post("/portal")
async def start_portal(
    user: Annotated[User, Depends(require_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    settings = get_settings()
    gateway = get_stripe_gateway(settings)
    payload = await create_portal(
        db,
        user=user,
        settings=settings,
        gateway=gateway,
    )
    return JSONResponse(status_code=200, content=payload, headers=_NO_STORE)


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    stripe_signature: Annotated[str | None, Header(alias="Stripe-Signature")] = None,
) -> JSONResponse:
    """Stripe webhook endpoint.

    Intentionally exempt from session cookie auth and CSRF origin validation;
    authenticity is enforced exclusively via raw-body HMAC verification
    (``Stripe-Signature`` + ``STRIPE_WEBHOOK_SECRET``).
    """

    settings = get_settings()
    # Read exact raw bytes before any JSON parsing so HMAC matches Stripe's digest.
    raw_body = await request.body()
    gateway = get_stripe_gateway(settings) if settings.stripe_api_configured else None
    try:
        result = await process_stripe_webhook(
            db,
            raw_body=raw_body,
            sig_header=stripe_signature,
            settings=settings,
            gateway=gateway,
        )
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(
            500,
            "webhook_processing_failed",
            "Transient failure while processing webhook; Stripe will retry.",
        ) from exc
    return JSONResponse(status_code=200, content=result, headers=_NO_STORE)
