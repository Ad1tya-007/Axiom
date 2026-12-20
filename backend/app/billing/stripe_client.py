"""Async Stripe SDK client wrapper with pinned API version, idempotency, and HMAC verification."""

from __future__ import annotations

import json
from typing import Any, Protocol

import stripe
from stripe import StripeClient

from app.api.errors import ApiError
from app.core.config import Settings
from app.core.logging import sanitize_error_message

# Pinned to the exact API version shipped with stripe==17.2.0 so Stripe Dashboard
# upgrades cannot unexpectedly alter API or webhook object shapes.
STRIPE_API_VERSION = "2026-12-16.endive"


class StripeGatewayError(Exception):
    """Sanitized wrapper for Stripe API failures (never exposes secret keys)."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        self.retryable = retryable
        super().__init__(sanitize_error_message(message))


def _to_plain_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict_recursive"):
        result = obj.to_dict_recursive()
        if isinstance(result, dict):
            return result
    if hasattr(obj, "to_dict"):
        result = obj.to_dict()
        if isinstance(result, dict):
            return result
    return dict(obj)


class BillingStripeGateway(Protocol):
    async def create_customer(
        self,
        *,
        email: str,
        name: str | None,
        user_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def create_checkout_session(
        self,
        *,
        params: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def retrieve_checkout_session(
        self,
        session_id: str,
    ) -> dict[str, Any]: ...

    async def create_portal_session(
        self,
        *,
        customer_id: str,
        return_url: str,
        configuration_id: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def retrieve_subscription(
        self,
        subscription_id: str,
    ) -> dict[str, Any]: ...


class StripeApiGateway:
    """Production async gateway backed by stripe.StripeClient + HTTPXClient."""

    def __init__(self, api_key: str, *, api_version: str = STRIPE_API_VERSION) -> None:
        self._client = StripeClient(
            api_key=api_key,
            stripe_version=api_version,
            max_network_retries=2,
            http_client=stripe.HTTPXClient(),
        )

    async def create_customer(
        self,
        *,
        email: str,
        name: str | None,
        user_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "email": email,
            "metadata": {"axiom_user_id": user_id},
        }
        if name:
            params["name"] = name
        try:
            customer = await self._client.v1.customers.create_async(
                params=params,  # type: ignore[arg-type]
                options={"idempotency_key": idempotency_key},
            )
            return _to_plain_dict(customer)
        except stripe.StripeError as exc:
            raise _wrap_stripe_error("Failed to create Stripe customer", exc) from exc

    async def create_checkout_session(
        self,
        *,
        params: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        try:
            session = await self._client.v1.checkout.sessions.create_async(
                params=params,  # type: ignore[arg-type]
                options={"idempotency_key": idempotency_key},
            )
            return _to_plain_dict(session)
        except stripe.StripeError as exc:
            raise _wrap_stripe_error("Failed to create Stripe Checkout session", exc) from exc

    async def retrieve_checkout_session(
        self,
        session_id: str,
    ) -> dict[str, Any]:
        try:
            session = await self._client.v1.checkout.sessions.retrieve_async(
                session_id,
                params={"expand": ["subscription", "payment_intent", "line_items"]},
            )
            return _to_plain_dict(session)
        except stripe.StripeError as exc:
            raise _wrap_stripe_error("Failed to retrieve Stripe Checkout session", exc) from exc

    async def create_portal_session(
        self,
        *,
        customer_id: str,
        return_url: str,
        configuration_id: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "customer": customer_id,
            "return_url": return_url,
        }
        if configuration_id:
            params["configuration"] = configuration_id
        try:
            session = await self._client.v1.billing_portal.sessions.create_async(
                params=params,  # type: ignore[arg-type]
                options={"idempotency_key": idempotency_key},
            )
            return _to_plain_dict(session)
        except stripe.StripeError as exc:
            raise _wrap_stripe_error("Failed to create Stripe Billing Portal session", exc) from exc

    async def retrieve_subscription(
        self,
        subscription_id: str,
    ) -> dict[str, Any]:
        try:
            sub = await self._client.v1.subscriptions.retrieve_async(subscription_id)
            return _to_plain_dict(sub)
        except stripe.StripeError as exc:
            raise _wrap_stripe_error("Failed to retrieve Stripe subscription", exc) from exc


def _wrap_stripe_error(prefix: str, exc: stripe.StripeError) -> StripeGatewayError:
    status = getattr(exc, "http_status", None)
    retryable = isinstance(
        exc,
        (stripe.APIConnectionError, stripe.RateLimitError),
    ) or (isinstance(status, int) and status >= 500)
    detail = getattr(exc, "user_message", None) or str(exc)
    return StripeGatewayError(f"{prefix}: {detail}", retryable=retryable)


def get_stripe_gateway(settings: Settings) -> BillingStripeGateway:
    api_key = settings.stripe_secret_key.get_secret_value()
    if not api_key:
        raise ApiError(
            503,
            "billing_not_configured",
            "Stripe billing is not configured on this server.",
        )
    return StripeApiGateway(api_key=api_key, api_version=STRIPE_API_VERSION)


def verify_webhook_signature(
    raw_body: bytes,
    sig_header: str | None,
    webhook_secret: str,
    *,
    tolerance: int = 300,
) -> dict[str, Any]:
    """Verify raw webhook bytes with Stripe's HMAC-SHA256 signature scheme."""

    if not webhook_secret:
        raise ApiError(
            503,
            "billing_not_configured",
            "Stripe webhook signing secret is not configured.",
        )
    if not sig_header or not sig_header.strip():
        raise ApiError(
            400,
            "invalid_webhook_signature",
            "Missing Stripe-Signature header.",
        )
    try:
        event = stripe.Webhook.construct_event(
            payload=raw_body,
            sig_header=sig_header,
            secret=webhook_secret,
            tolerance=tolerance,
        )
    except (ValueError, json.JSONDecodeError) as exc:
        raise ApiError(
            400,
            "invalid_webhook_payload",
            "Invalid webhook payload.",
        ) from exc
    except stripe.SignatureVerificationError as exc:
        raise ApiError(
            400,
            "invalid_webhook_signature",
            "Webhook signature verification failed.",
        ) from exc
    return _to_plain_dict(event)
