"""Plan catalog, server-side Stripe Price ID allowlists, and tier entitlements."""

from __future__ import annotations

from dataclasses import dataclass

from app.api.errors import ApiError
from app.core.config import Settings
from app.domain.schemas import SUPPORTED_MODELS

FREE_ALLOWED_MODELS: tuple[str, ...] = ("gpt-4o-mini", "gpt-4.1-mini")
PRO_ALLOWED_MODELS: tuple[str, ...] = SUPPORTED_MODELS

FREE_ALLOWED_BUDGETS: tuple[str, ...] = ("tight", "standard")
PRO_ALLOWED_BUDGETS: tuple[str, ...] = ("tight", "standard", "extended")

ALL_DEPTHS: tuple[str, ...] = ("survey", "standard", "deep")


@dataclass(frozen=True)
class TopUpPackSpec:
    code: str
    name: str
    runs: int
    price_cents: int
    stripe_price_id: str

    @property
    def configured(self) -> bool:
        return bool(self.stripe_price_id)


def topup_packs(settings: Settings) -> tuple[TopUpPackSpec, ...]:
    return (
        TopUpPackSpec(
            code="pack_small",
            name=f"{settings.billing_pack_small_runs}-Run Pack",
            runs=settings.billing_pack_small_runs,
            price_cents=settings.billing_pack_small_price_cents,
            stripe_price_id=settings.stripe_price_pack_small,
        ),
        TopUpPackSpec(
            code="pack_large",
            name=f"{settings.billing_pack_large_runs}-Run Pack",
            runs=settings.billing_pack_large_runs,
            price_cents=settings.billing_pack_large_price_cents,
            stripe_price_id=settings.stripe_price_pack_large,
        ),
    )


def resolve_subscription_price(
    plan: str,
    interval: str,
    settings: Settings,
) -> str:
    """Resolve an allowlisted subscription Stripe Price ID from server config."""

    if plan != "pro":
        raise ApiError(422, "invalid_plan", f"Unsupported subscription plan {plan!r}.")
    if interval == "month":
        price_id = settings.stripe_price_pro_monthly
    elif interval == "year":
        price_id = settings.stripe_price_pro_annual
    else:
        raise ApiError(
            422,
            "invalid_interval",
            f"Unsupported billing interval {interval!r}. Use 'month' or 'year'.",
        )
    if not price_id:
        raise ApiError(
            503,
            "billing_not_configured",
            f"Stripe price for Pro ({interval}) is not configured.",
        )
    return price_id


def resolve_pack_spec(pack_code: str, settings: Settings) -> TopUpPackSpec:
    """Resolve an allowlisted one-time top-up pack from server config."""

    for pack in topup_packs(settings):
        if pack.code == pack_code:
            if not pack.configured:
                raise ApiError(
                    503,
                    "billing_not_configured",
                    f"Stripe price for top-up pack {pack_code!r} is not configured.",
                )
            return pack
    raise ApiError(422, "invalid_pack", f"Unsupported top-up pack {pack_code!r}.")


def match_subscription_price(
    price_id: str | None,
    settings: Settings,
) -> tuple[str, str] | None:
    """Map a Stripe Price ID back to (plan_tier, billing_interval)."""

    if not price_id:
        return None
    if settings.stripe_price_pro_monthly and price_id == settings.stripe_price_pro_monthly:
        return ("pro", "month")
    if settings.stripe_price_pro_annual and price_id == settings.stripe_price_pro_annual:
        return ("pro", "year")
    return None


def match_pack_by_price_id(
    price_id: str | None,
    settings: Settings,
) -> TopUpPackSpec | None:
    if not price_id:
        return None
    for pack in topup_packs(settings):
        if pack.stripe_price_id and pack.stripe_price_id == price_id:
            return pack
    return None


def match_pack_by_code(
    pack_code: str | None,
    settings: Settings,
) -> TopUpPackSpec | None:
    if not pack_code:
        return None
    for pack in topup_packs(settings):
        if pack.code == pack_code:
            return pack
    return None


def present_billing_catalog(settings: Settings) -> dict[str, object]:
    """Public pricing catalog without leaking Stripe secret keys or raw Price IDs."""

    packs = [
        {
            "code": pack.code,
            "name": pack.name,
            "runs": pack.runs,
            "priceCents": pack.price_cents,
            "currency": "usd",
            "available": bool(settings.stripe_api_configured and pack.configured),
            "neverExpires": True,
        }
        for pack in topup_packs(settings)
    ]

    monthly_cents = settings.billing_pro_monthly_price_cents
    annual_cents = settings.billing_pro_annual_price_cents
    annual_savings_pct = (
        max(0, round((1 - (annual_cents / (monthly_cents * 12))) * 100))
        if monthly_cents > 0
        else 0
    )

    return {
        "billingEnabled": settings.billing_enabled,
        "currency": "usd",
        "plans": [
            {
                "tier": "free",
                "name": "Free",
                "description": "Private research workspace to test durable DAG runs and approval gates.",
                "monthlyRuns": settings.billing_free_monthly_runs,
                "monthlyPriceCents": 0,
                "annualPriceCents": 0,
                "annualSavingsPercent": 0,
                "allowedModels": list(FREE_ALLOWED_MODELS),
                "allowedBudgets": list(FREE_ALLOWED_BUDGETS),
                "allowedDepths": list(ALL_DEPTHS),
                "monthlyAvailable": True,
                "annualAvailable": False,
                "features": [
                    f"{settings.billing_free_monthly_runs} research runs per month",
                    "Fast mini models (gpt-4o-mini, gpt-4.1-mini)",
                    "Tight (12) and Standard (30) tool-call budgets",
                    "Two-stage plan & evidence approval gates",
                    "Markdown report & JSON trace exports",
                ],
            },
            {
                "tier": "pro",
                "name": "Pro",
                "description": "High-capacity research with flagship models and extended tool budgets.",
                "monthlyRuns": settings.billing_pro_monthly_runs,
                "monthlyPriceCents": monthly_cents,
                "annualPriceCents": annual_cents,
                "annualSavingsPercent": annual_savings_pct,
                "allowedModels": list(PRO_ALLOWED_MODELS),
                "allowedBudgets": list(PRO_ALLOWED_BUDGETS),
                "allowedDepths": list(ALL_DEPTHS),
                "monthlyAvailable": bool(
                    settings.stripe_api_configured and settings.stripe_price_pro_monthly
                ),
                "annualAvailable": bool(
                    settings.stripe_api_configured and settings.stripe_price_pro_annual
                ),
                "features": [
                    f"{settings.billing_pro_monthly_runs} research runs per billing period",
                    "All models including gpt-4o and gpt-4.1",
                    "Extended tool-call budget (up to 60 calls per run)",
                    "Priority self-serve invoices & billing portal",
                    "Compatible with never-expiring top-up run packs",
                ],
            },
        ],
        "packs": packs,
    }
