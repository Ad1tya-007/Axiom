"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import {
  ArrowRight,
  Check,
  Coins,
  ExternalLink,
  LoaderCircle,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  createBillingCheckout,
  createBillingPortal,
  getBillingPlans,
  getBillingSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  DEFAULT_BILLING_CATALOG,
  formatUsdCents,
} from "@/lib/billing";
import type {
  BillingCatalog,
  BillingInterval,
  BillingPackCode,
  BillingSummary,
} from "@/lib/types";

type PricingCatalogSectionProps = {
  compact?: boolean;
};

export function PricingCatalogSection({ compact = false }: PricingCatalogSectionProps) {
  const { status, user, isAdmin } = useAuth();
  const signedIn = status === "authenticated" && Boolean(user);

  const [catalog, setCatalog] = useState<BillingCatalog>(DEFAULT_BILLING_CATALOG);
  const [summary, setSummary] = useState<BillingSummary | null>(null);
  const [interval, setInterval] = useState<BillingInterval>("month");
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    let active = true;
    getBillingPlans()
      .then((data) => {
        if (active) setCatalog(data);
      })
      .catch(() => {
        /* Keep default catalog copy when offline or previewing. */
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!signedIn) return;
    let active = true;
    getBillingSummary()
      .then((data) => {
        if (active) setSummary(data);
      })
      .catch(() => {
        if (active) setSummary(null);
      });
    return () => {
      active = false;
    };
  }, [signedIn]);

  const activeSummary = signedIn ? summary : null;
  const freePlan = catalog.plans.find((p) => p.tier === "free") ?? DEFAULT_BILLING_CATALOG.plans[0];
  const proPlan = catalog.plans.find((p) => p.tier === "pro") ?? DEFAULT_BILLING_CATALOG.plans[1];
  const isActivePro =
    activeSummary?.planTier === "pro" &&
    (activeSummary.subscriptionStatus === "active" ||
      activeSummary.subscriptionStatus === "trialing" ||
      activeSummary.subscriptionStatus === "past_due");

  const proPriceAvailable =
    interval === "year" ? proPlan.annualAvailable : proPlan.monthlyAvailable;

  async function handleStartProCheckout() {
    setErrorMessage("");
    setBusyKey(`pro-${interval}`);
    try {
      const res = await createBillingCheckout({
        kind: "subscription",
        plan: "pro",
        interval,
      });
      window.location.assign(res.url);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "already_subscribed") {
        await handleOpenPortal();
        return;
      }
      setErrorMessage(
        caught instanceof Error
          ? caught.message
          : "Unable to start Stripe Checkout right now.",
      );
      setBusyKey(null);
    }
  }

  async function handleBuyPack(packCode: BillingPackCode) {
    setErrorMessage("");
    setBusyKey(`pack-${packCode}`);
    try {
      const res = await createBillingCheckout({
        kind: "pack",
        packCode,
      });
      window.location.assign(res.url);
    } catch (caught) {
      setErrorMessage(
        caught instanceof Error
          ? caught.message
          : "Unable to start top-up checkout right now.",
      );
      setBusyKey(null);
    }
  }

  async function handleOpenPortal() {
    setErrorMessage("");
    setBusyKey("portal");
    try {
      const res = await createBillingPortal();
      window.location.assign(res.url);
    } catch (caught) {
      setErrorMessage(
        caught instanceof Error
          ? caught.message
          : "Unable to open the Stripe Billing Portal right now.",
      );
      setBusyKey(null);
    }
  }

  const displayedProPrice =
    interval === "year"
      ? formatUsdCents(Math.round(proPlan.annualPriceCents / 12))
      : formatUsdCents(proPlan.monthlyPriceCents);

  return (
    <div className="pricing-stack">
      <div className="pricing-head-row">
        <div>
          <p className="meta-label">Pricing</p>
          <h2 className="landing-section-title" style={{ marginTop: 6 }}>
            Start free, upgrade for flagship models, or top up anytime.
          </h2>
          {!compact ? (
            <p className="body-copy" style={{ marginTop: 8, maxWidth: "60ch" }}>
              Every account includes free monthly runs with no credit card required. Upgrade to Pro
              for 50 monthly runs, flagship models (gpt-4o & gpt-4.1), and extended 60-call
              budgets—or add never-expiring top-up packs whenever you need burst capacity.
            </p>
          ) : null}
        </div>

        <div className="pricing-interval-wrap">
          <span className="sr-only" id="billing-interval-label">
            Billing interval
          </span>
          <SegmentedControl
            aria-labelledby="billing-interval-label"
            value={interval}
            onValueChange={(value) => {
              if (value === "month" || value === "year") setInterval(value);
            }}
          >
            <SegmentedControlIndicator />
            <SegmentedControlItem value="month">Monthly</SegmentedControlItem>
            <SegmentedControlItem value="year">
              Annual
              {proPlan.annualSavingsPercent > 0 ? (
                <span className="pricing-save-pill">Save {proPlan.annualSavingsPercent}%</span>
              ) : null}
            </SegmentedControlItem>
          </SegmentedControl>
        </div>
      </div>

      {!catalog.billingEnabled ? (
        <p className="banner banner-info" style={{ margin: 0 }}>
          Billing preview mode: quotas are currently unenforced while Stripe Checkout is in staged
          rollout. Plans below show the production tier structure.
        </p>
      ) : null}

      {errorMessage ? (
        <p className="banner banner-error" style={{ margin: 0 }} role="alert">
          {errorMessage}
        </p>
      ) : null}

      <div className="pricing-tiers-grid">
        <article className="panel panel-pad pricing-card">
          <div className="pricing-card-head">
            <span className="meta-label">Starter</span>
            <h3 className="pricing-tier-name">{freePlan.name}</h3>
            <p className="body-copy" style={{ margin: "6px 0 0" }}>
              {freePlan.description}
            </p>
          </div>
          <div className="pricing-price-row">
            <span className="pricing-amount">$0</span>
            <span className="meta">/ month · forever</span>
          </div>
          <ul className="pricing-feature-list">
            {freePlan.features.map((feature) => (
              <li key={feature}>
                <Check aria-hidden="true" width={14} height={14} />
                <span>{feature}</span>
              </li>
            ))}
          </ul>
          <div className="pricing-card-foot">
            {signedIn ? (
              <Link href="/research" className="btn pricing-cta-btn">
                {summary?.planTier === "free" && !isAdmin ? "Current plan · Open workspace" : "Open workspace"}
              </Link>
            ) : (
              <Link href="/signup" className="btn pricing-cta-btn">
                Get started free
                <ArrowRight aria-hidden="true" width={14} height={14} />
              </Link>
            )}
          </div>
        </article>

        <article className="panel panel-pad pricing-card pricing-card-featured">
          <div className="pricing-card-head">
            <div className="pricing-badge-row">
              <span className="meta-label">Recommended</span>
              <span className="plan-pill plan-pill-pro">
                <Sparkles aria-hidden="true" width={11} height={11} />
                Pro
              </span>
            </div>
            <h3 className="pricing-tier-name">{proPlan.name}</h3>
            <p className="body-copy" style={{ margin: "6px 0 0" }}>
              {proPlan.description}
            </p>
          </div>
          <div className="pricing-price-row">
            <span className="pricing-amount">{displayedProPrice}</span>
            <span className="meta">
              / month
              {interval === "year"
                ? ` · billed ${formatUsdCents(proPlan.annualPriceCents)}/yr`
                : " · cancel anytime"}
            </span>
          </div>
          <ul className="pricing-feature-list">
            {proPlan.features.map((feature) => (
              <li key={feature}>
                <Check aria-hidden="true" width={14} height={14} />
                <span>{feature}</span>
              </li>
            ))}
          </ul>
          <div className="pricing-card-foot">
            {!signedIn ? (
              <Link href="/signup?next=/pricing" className="btn btn-primary pricing-cta-btn">
                Create account to upgrade
                <ArrowRight aria-hidden="true" width={14} height={14} />
              </Link>
            ) : isAdmin ? (
              <Link href="/settings" className="btn pricing-cta-btn">
                Admin · Unlimited access included
              </Link>
            ) : isActivePro ? (
              <button
                type="button"
                className="btn btn-primary pricing-cta-btn"
                disabled={busyKey !== null || !summary?.canManageBilling}
                onClick={() => void handleOpenPortal()}
              >
                {busyKey === "portal" ? (
                  <LoaderCircle aria-hidden="true" width={14} height={14} className="spin" />
                ) : (
                  <ExternalLink aria-hidden="true" width={14} height={14} />
                )}
                Manage Pro subscription
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary pricing-cta-btn"
                disabled={busyKey !== null || !proPriceAvailable}
                onClick={() => void handleStartProCheckout()}
              >
                {busyKey === `pro-${interval}` ? (
                  <LoaderCircle aria-hidden="true" width={14} height={14} className="spin" />
                ) : (
                  <ArrowRight aria-hidden="true" width={14} height={14} />
                )}
                {proPriceAvailable
                  ? `Upgrade to Pro (${interval === "year" ? "Annual" : "Monthly"})`
                  : "Pro checkout available once Stripe is configured"}
              </button>
            )}
          </div>
        </article>
      </div>

      <section className="panel panel-pad pricing-packs-panel" aria-label="Top-up run credit packs">
        <div className="pricing-packs-head">
          <div>
            <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <Coins aria-hidden="true" width={15} height={15} style={{ color: "var(--signal)" }} />
              <span className="meta-label">One-time top-up run packs</span>
            </div>
            <h3 className="section-heading" style={{ marginTop: 4 }}>
              Never-expiring burst credits
            </h3>
            <p className="body-copy" style={{ marginTop: 4, maxWidth: "60ch" }}>
              Top-up credits are consumed automatically only after your monthly included runs are
              used up. Available on both Free and Pro accounts.
            </p>
          </div>
        </div>

        <div className="pricing-packs-grid">
          {catalog.packs.map((pack) => (
            <div key={pack.code} className="pricing-pack-card">
              <div>
                <div className="pricing-pack-title-row">
                  <strong className="pricing-pack-name">{pack.name}</strong>
                  <span className="pricing-pack-price">{formatUsdCents(pack.priceCents)}</span>
                </div>
                <p className="meta" style={{ margin: "4px 0 0" }}>
                  {pack.runs} research runs · one-time payment · never expires
                </p>
              </div>
              <div>
                {!signedIn ? (
                  <Link href="/signup?next=/pricing" className="btn btn-sm pricing-pack-btn">
                    Sign up to buy
                  </Link>
                ) : isAdmin ? (
                  <span className="meta">Unlimited (Admin)</span>
                ) : (
                  <button
                    type="button"
                    className="btn btn-sm pricing-pack-btn"
                    disabled={busyKey !== null || !pack.available}
                    onClick={() => void handleBuyPack(pack.code)}
                  >
                    {busyKey === `pack-${pack.code}` ? (
                      <LoaderCircle aria-hidden="true" width={13} height={13} className="spin" />
                    ) : null}
                    {pack.available ? `Buy ${pack.runs} runs` : "Coming soon"}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
