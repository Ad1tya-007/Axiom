"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Coins,
  CreditCard,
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
  syncBillingCheckout,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  DEFAULT_BILLING_CATALOG,
  formatUsdCents,
  planBadgeLabel,
  subscriptionStatusLabel,
  usagePercentage,
} from "@/lib/billing";
import { formatDate } from "@/lib/formatters";
import type {
  BillingCatalog,
  BillingInterval,
  BillingPackCode,
  BillingSummary,
} from "@/lib/types";

export function BillingSection() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isAdmin } = useAuth();

  const [summary, setSummary] = useState<BillingSummary | null>(null);
  const [catalog, setCatalog] = useState<BillingCatalog>(DEFAULT_BILLING_CATALOG);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "success" | "info" | "error"; text: string } | null>(
    null,
  );
  const syncedSessionRef = useRef<string | null>(null);
  const handledReturnRef = useRef<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([getBillingSummary(), getBillingPlans()])
      .then(([sum, cat]) => {
        if (!active) return;
        setSummary(sum);
        setCatalog(cat);
      })
      .catch(() => {
        /* Leave loading false; user sees calm fallback. */
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const billingParam = searchParams.get("billing");
    const sessionId = searchParams.get("session_id");
    let active = true;

    if (billingParam === "success" && sessionId && syncedSessionRef.current !== sessionId) {
      syncedSessionRef.current = sessionId;
      syncBillingCheckout(sessionId)
        .then((res) => {
          if (!active) return;
          setSummary(res.summary);
          if (res.mode === "payment" && res.creditsGranted > 0) {
            setNotice({
              tone: "success",
              text: `Top-up complete: +${res.creditsGranted} never-expiring run credits added to your account.`,
            });
          } else if (res.mode === "subscription" && res.synced) {
            setNotice({
              tone: "success",
              text: "Welcome to Axiom Pro. Your upgraded quota and flagship models are active now.",
            });
          } else {
            setNotice({
              tone: "success",
              text: "Payment confirmed and billing status refreshed.",
            });
          }
          router.replace("/settings");
        })
        .catch((err) => {
          if (!active) return;
          setNotice({
            tone: "error",
            text:
              err instanceof Error
                ? err.message
                : "Payment succeeded, but syncing billing status failed. Refresh in a moment.",
          });
        });
    } else if (
      (billingParam === "canceled" || billingParam === "portal_return") &&
      handledReturnRef.current !== billingParam
    ) {
      handledReturnRef.current = billingParam;
      getBillingSummary()
        .then((sum) => {
          if (!active) return;
          setSummary(sum);
        })
        .catch(() => {
          /* Ignore refresh errors when returning from Stripe. */
        })
        .finally(() => {
          if (!active) return;
          setNotice({
            tone: "info",
            text:
              billingParam === "canceled"
                ? "Checkout was canceled. No changes were made to your plan."
                : "Returned from Stripe Billing Portal. Plan status is up to date.",
          });
          router.replace("/settings");
        });
    }

    return () => {
      active = false;
    };
  }, [router, searchParams]);

  async function handleCheckoutPro(interval: BillingInterval) {
    setNotice(null);
    setBusyAction(`pro-${interval}`);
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
      setNotice({
        tone: "error",
        text:
          caught instanceof Error
            ? caught.message
            : "Could not start Stripe Checkout right now.",
      });
      setBusyAction(null);
    }
  }

  async function handleBuyPack(packCode: BillingPackCode) {
    setNotice(null);
    setBusyAction(`pack-${packCode}`);
    try {
      const res = await createBillingCheckout({ kind: "pack", packCode });
      window.location.assign(res.url);
    } catch (caught) {
      setNotice({
        tone: "error",
        text:
          caught instanceof Error
            ? caught.message
            : "Could not start top-up checkout right now.",
      });
      setBusyAction(null);
    }
  }

  async function handleOpenPortal() {
    setNotice(null);
    setBusyAction("portal");
    try {
      const res = await createBillingPortal();
      window.location.assign(res.url);
    } catch (caught) {
      setNotice({
        tone: "error",
        text:
          caught instanceof Error
            ? caught.message
            : "Could not open the Stripe Billing Portal.",
      });
      setBusyAction(null);
    }
  }

  const proPlan = catalog.plans.find((p) => p.tier === "pro") ?? DEFAULT_BILLING_CATALOG.plans[1];
  const pct = summary ? usagePercentage(summary.usage.runsUsed, summary.usage.runsLimit) : 0;
  const isPro = summary?.planTier === "pro";

  return (
    <section id="billing" className="panel panel-pad">
      <div className="billing-section-head">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <CreditCard aria-hidden="true" width={15} height={15} style={{ color: "var(--signal)" }} />
            <p className="meta-label" style={{ margin: 0 }}>
              Plan & Billing
            </p>
          </div>
          <div className="settings-account-title-row" style={{ marginTop: 6 }}>
            <h2 className="section-heading">
              {loading ? "Loading billing…" : planBadgeLabel(summary, isAdmin)}
            </h2>
            {summary ? (
              <span
                className={`plan-pill${isPro ? " plan-pill-pro" : ""}${
                  summary.subscriptionStatus === "past_due" ? " plan-pill-warning" : ""
                }`}
              >
                {isPro ? <Sparkles aria-hidden="true" width={11} height={11} /> : null}
                {subscriptionStatusLabel(summary.subscriptionStatus, summary.cancelAtPeriodEnd)}
              </span>
            ) : null}
          </div>
        </div>

        <div className="billing-head-actions">
          <Link href="/pricing" className="btn btn-sm">
            Compare plans
          </Link>
          {summary?.canManageBilling ? (
            <button
              type="button"
              className="btn btn-sm"
              disabled={busyAction !== null}
              onClick={() => void handleOpenPortal()}
            >
              {busyAction === "portal" ? (
                <LoaderCircle aria-hidden="true" width={13} height={13} className="spin" />
              ) : (
                <ExternalLink aria-hidden="true" width={13} height={13} />
              )}
              Manage billing & invoices
            </button>
          ) : null}
        </div>
      </div>

      {notice ? (
        <p
          className={`banner banner-${notice.tone}`}
          style={{ marginTop: 12, marginBottom: 0 }}
          role={notice.tone === "error" ? "alert" : "status"}
        >
          {notice.text}
        </p>
      ) : null}

      {summary && !summary.billingEnabled ? (
        <p className="banner banner-info" style={{ marginTop: 12, marginBottom: 0 }}>
          Billing enforcement is currently disabled in this environment (`BILLING_ENABLED=false`).
          All models and unlimited runs are active for testing.
        </p>
      ) : null}

      {summary?.subscriptionStatus === "past_due" ? (
        <div className="billing-alert billing-alert-warning" role="alert">
          <AlertTriangle aria-hidden="true" width={16} height={16} />
          <div style={{ flex: 1 }}>
            <strong>Subscription payment past due</strong>
            <p className="body-copy" style={{ margin: "2px 0 0" }}>
              {summary.pastDueBlocked
                ? "Your grace period has ended and new runs are paused until your payment method is updated."
                : summary.graceEndsAt
                  ? `Update your payment method before ${formatDate(summary.graceEndsAt)} to avoid interruption.`
                  : "Update your payment method in the Stripe Billing Portal to keep Pro access uninterrupted."}
            </p>
          </div>
          {summary.canManageBilling ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busyAction !== null}
              onClick={() => void handleOpenPortal()}
            >
              Update payment method
            </button>
          ) : null}
        </div>
      ) : null}

      {summary?.cancelAtPeriodEnd && summary.subscriptionStatus === "active" ? (
        <div className="billing-alert billing-alert-info" role="status">
          <div style={{ flex: 1 }}>
            <strong>Cancellation scheduled</strong>
            <p className="body-copy" style={{ margin: "2px 0 0" }}>
              Your Pro subscription remains active through {formatDate(summary.currentPeriodEnd)},
              then switches to Free. Your run history and top-up credits stay intact.
            </p>
          </div>
          {summary.canManageBilling ? (
            <button
              type="button"
              className="btn btn-sm"
              disabled={busyAction !== null}
              onClick={() => void handleOpenPortal()}
            >
              Resume in Billing Portal
            </button>
          ) : null}
        </div>
      ) : null}

      {summary ? (
        <div className="billing-meters-grid">
          <div className="billing-meter-card">
            <div className="billing-meter-head">
              <span className="meta-label">Monthly included runs</span>
              <strong className="billing-meter-value">
                {summary.usage.unlimited
                  ? `${summary.usage.runsUsed} used · Unlimited`
                  : `${summary.usage.runsUsed} / ${summary.usage.runsLimit ?? 0}`}
              </strong>
            </div>
            {!summary.usage.unlimited ? (
              <div
                className="billing-progress-track"
                role="progressbar"
                aria-valuenow={pct}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label="Monthly included runs used"
              >
                <div
                  className={`billing-progress-fill${pct >= 100 ? " is-full" : ""}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            ) : null}
            <p className="meta" style={{ margin: "6px 0 0" }}>
              {summary.usage.unlimited
                ? isAdmin
                  ? "Administrator accounts bypass run quotas and model/budget limits."
                  : "Quota enforcement is off in this environment."
                : `Resets ${formatDate(summary.usage.periodEnd)} · ${summary.usage.remainingIncluded ?? 0} remaining`}
            </p>
          </div>

          <div className="billing-meter-card">
            <div className="billing-meter-head">
              <span className="meta-label" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <Coins aria-hidden="true" width={13} height={13} />
                Top-up run credits
              </span>
              <strong className="billing-meter-value">
                {summary.usage.creditBalance}
              </strong>
            </div>
            <p className="meta" style={{ margin: "6px 0 0" }}>
              Never expire. Used automatically only after your monthly included runs are exhausted.
            </p>
          </div>
        </div>
      ) : null}

      {!isAdmin && summary ? (
        <div className="billing-actions-panel">
          {!isPro || summary.subscriptionStatus === "canceled" ? (
            <div className="billing-upgrade-row">
              <div>
                <h3 className="section-heading">Upgrade to Pro</h3>
                <p className="meta" style={{ margin: "3px 0 0" }}>
                  {proPlan.monthlyRuns} runs/period, gpt-4o & gpt-4.1, and 60-call extended budgets.
                </p>
              </div>
              <div className="billing-btn-group">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busyAction !== null || !proPlan.monthlyAvailable}
                  onClick={() => void handleCheckoutPro("month")}
                >
                  {busyAction === "pro-month" ? (
                    <LoaderCircle aria-hidden="true" width={13} height={13} className="spin" />
                  ) : null}
                  Pro Monthly · {formatUsdCents(proPlan.monthlyPriceCents)}/mo
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={busyAction !== null || !proPlan.annualAvailable}
                  onClick={() => void handleCheckoutPro("year")}
                >
                  {busyAction === "pro-year" ? (
                    <LoaderCircle aria-hidden="true" width={13} height={13} className="spin" />
                  ) : null}
                  Pro Annual · {formatUsdCents(proPlan.annualPriceCents)}/yr
                </button>
              </div>
            </div>
          ) : null}

          <div className="billing-upgrade-row">
            <div>
              <h3 className="section-heading">Buy top-up run pack</h3>
              <p className="meta" style={{ margin: "3px 0 0" }}>
                One-time credit packs that never expire and stack on top of your monthly quota.
              </p>
            </div>
            <div className="billing-btn-group">
              {catalog.packs.map((pack) => (
                <button
                  key={pack.code}
                  type="button"
                  className="btn btn-sm"
                  disabled={busyAction !== null || !pack.available}
                  onClick={() => void handleBuyPack(pack.code)}
                >
                  {busyAction === `pack-${pack.code}` ? (
                    <LoaderCircle aria-hidden="true" width={13} height={13} className="spin" />
                  ) : null}
                  {pack.name} · {formatUsdCents(pack.priceCents)}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
