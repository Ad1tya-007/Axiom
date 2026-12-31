"use client";

import { useCallback, useEffect, useState } from "react";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@ui-sdk/react/select";
import {
  CheckCircle2,
  ChevronDown,
  Coins,
  CreditCard,
  LoaderCircle,
  RefreshCw,
  Search,
  Webhook,
  X,
  XCircle,
} from "lucide-react";
import { PageHeader } from "@/components/ui/PageHeader";
import {
  countConfiguredPrices,
  subscriptionStatusTone,
  webhookStatusLabel,
  webhookStatusTone,
} from "@/lib/admin-billing";
import {
  getAdminBillingAccounts,
  getAdminBillingOverview,
  getAdminBillingWebhooks,
} from "@/lib/api";
import { subscriptionStatusLabel } from "@/lib/billing";
import { formatTimestamp } from "@/lib/formatters";
import type {
  AdminBillingAccountItem,
  AdminBillingOverview,
  AdminBillingWebhookItem,
  AdminBillingWebhookStatus,
  BillingPlanTier,
  BillingSubscriptionStatus,
} from "@/lib/types";

type AuditTab = "accounts" | "webhooks";
type WindowChoice = "24" | "168" | "720" | "all";

const planFilterOptions: { value: "all" | BillingPlanTier; label: string }[] = [
  { value: "all", label: "All plans" },
  { value: "pro", label: "Pro" },
  { value: "free", label: "Free" },
];

const accountStatusOptions: { value: "all" | BillingSubscriptionStatus; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "active", label: "Active" },
  { value: "past_due", label: "Past due" },
  { value: "canceled", label: "Canceled" },
  { value: "trialing", label: "Trialing" },
  { value: "free", label: "Free" },
  { value: "incomplete", label: "Incomplete" },
  { value: "unpaid", label: "Unpaid" },
];

const webhookStatusOptions: { value: "all" | AdminBillingWebhookStatus; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "processed", label: "Processed" },
  { value: "failed", label: "Failed" },
  { value: "ignored", label: "Ignored" },
  { value: "processing", label: "Processing" },
];

function tonePillClass(tone: "success" | "warning" | "danger" | "neutral") {
  switch (tone) {
    case "success":
      return "plan-pill plan-pill-pro";
    case "warning":
      return "plan-pill plan-pill-warning";
    case "danger":
      return "plan-pill plan-pill-danger";
    default:
      return "plan-pill";
  }
}

export function BillingAuditScreen() {
  const [tab, setTab] = useState<AuditTab>("accounts");
  const [overview, setOverview] = useState<AdminBillingOverview | null>(null);

  // Accounts filters
  const [planFilter, setPlanFilter] = useState<"all" | BillingPlanTier>("all");
  const [accountStatus, setAccountStatus] = useState<"all" | BillingSubscriptionStatus>("all");
  const [accountSearchInput, setAccountSearchInput] = useState("");
  const [accountSearch, setAccountSearch] = useState("");
  const [accounts, setAccounts] = useState<AdminBillingAccountItem[]>([]);
  const [accountsCursor, setAccountsCursor] = useState<string | null>(null);

  // Webhooks filters
  const [webhookStatus, setWebhookStatus] = useState<"all" | AdminBillingWebhookStatus>("all");
  const [webhookWindow, setWebhookWindow] = useState<WindowChoice>("168");
  const [webhookSearchInput, setWebhookSearchInput] = useState("");
  const [webhookSearch, setWebhookSearch] = useState("");
  const [webhooks, setWebhooks] = useState<AdminBillingWebhookItem[]>([]);
  const [webhooksCursor, setWebhooksCursor] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);

  const buildAccountsQuery = useCallback(
    () => ({
      limit: 50,
      ...(planFilter !== "all" ? { planTier: planFilter } : {}),
      ...(accountStatus !== "all" ? { status: accountStatus } : {}),
      ...(accountSearch.trim() ? { q: accountSearch.trim() } : {}),
    }),
    [accountSearch, accountStatus, planFilter],
  );

  const buildWebhooksQuery = useCallback(
    () => ({
      limit: 50,
      ...(webhookStatus !== "all" ? { status: webhookStatus } : {}),
      ...(webhookWindow !== "all" ? { sinceHours: Number(webhookWindow) } : {}),
      ...(webhookSearch.trim() ? { q: webhookSearch.trim() } : {}),
    }),
    [webhookSearch, webhookStatus, webhookWindow],
  );

  useEffect(() => {
    let active = true;
    getAdminBillingOverview()
      .then((data) => {
        if (active) setOverview(data);
      })
      .catch((err) => {
        if (active) {
          setErrorMessage(
            err instanceof Error ? err.message : "Could not load billing overview.",
          );
        }
      });
    return () => {
      active = false;
    };
  }, [refreshTick]);

  useEffect(() => {
    let active = true;
    if (tab === "accounts") {
      getAdminBillingAccounts(buildAccountsQuery())
        .then((res) => {
          if (!active) return;
          setAccounts(res.accounts);
          setAccountsCursor(res.nextCursor);
          setErrorMessage("");
        })
        .catch((err) => {
          if (!active) return;
          setErrorMessage(
            err instanceof Error ? err.message : "Could not load billing accounts.",
          );
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    } else {
      getAdminBillingWebhooks(buildWebhooksQuery())
        .then((res) => {
          if (!active) return;
          setWebhooks(res.events);
          setWebhooksCursor(res.nextCursor);
          setErrorMessage("");
        })
        .catch((err) => {
          if (!active) return;
          setErrorMessage(
            err instanceof Error ? err.message : "Could not load Stripe webhook events.",
          );
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }
    return () => {
      active = false;
    };
  }, [buildAccountsQuery, buildWebhooksQuery, refreshTick, tab]);

  function handleRefresh() {
    setLoading(true);
    setErrorMessage("");
    setRefreshTick((tick) => tick + 1);
  }

  async function handleLoadMoreAccounts(cursor: string) {
    setLoadingMore(true);
    setErrorMessage("");
    try {
      const res = await getAdminBillingAccounts({ ...buildAccountsQuery(), cursor });
      setAccounts((prev) => [...prev, ...res.accounts]);
      setAccountsCursor(res.nextCursor);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not load more accounts.");
    } finally {
      setLoadingMore(false);
    }
  }

  async function handleLoadMoreWebhooks(cursor: string) {
    setLoadingMore(true);
    setErrorMessage("");
    try {
      const res = await getAdminBillingWebhooks({ ...buildWebhooksQuery(), cursor });
      setWebhooks((prev) => [...prev, ...res.events]);
      setWebhooksCursor(res.nextCursor);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not load more webhook events.");
    } finally {
      setLoadingMore(false);
    }
  }

  const proCount = overview?.accounts.byPlan.pro ?? 0;
  const freeCount = overview?.accounts.byPlan.free ?? 0;
  const configuredPrices = overview ? countConfiguredPrices(overview.config) : 0;

  return (
    <div className="page">
      <div className="page-wide stack">
      <PageHeader
        title="Billing Audit"
        subtitle="Inspect subscription accounts, top-up credit ledger balances, and Stripe webhook deliveries without exposing secrets."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleRefresh}
            disabled={loading}
          >
            <RefreshCw aria-hidden="true" width={14} height={14} />
            Refresh
          </button>
        }
      />

      {errorMessage ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 16 }}>
          <span>{errorMessage}</span>
        </div>
      ) : null}

      {/* Overview KPI strip */}
      <div className="billing-audit-kpis">
        <div className="panel panel-pad billing-audit-kpi">
          <p className="meta-label">
            <CreditCard aria-hidden="true" width={12} height={12} style={{ marginRight: 5 }} />
            Pro accounts
          </p>
          <p className="billing-audit-kpi-val">{proCount}</p>
          <p className="meta" style={{ margin: 0 }}>
            {freeCount} Free · {overview?.accounts.totalUsers ?? 0} total users
          </p>
        </div>

        <div className="panel panel-pad billing-audit-kpi">
          <p className="meta-label">Attention needed</p>
          <p className="billing-audit-kpi-val">
            {(overview?.accounts.pastDue ?? 0) + (overview?.accounts.cancelingAtPeriodEnd ?? 0)}
          </p>
          <p className="meta" style={{ margin: 0 }}>
            {overview?.accounts.pastDue ?? 0} past due ·{" "}
            {overview?.accounts.cancelingAtPeriodEnd ?? 0} canceling
          </p>
        </div>

        <div className="panel panel-pad billing-audit-kpi">
          <p className="meta-label">
            <Coins aria-hidden="true" width={12} height={12} style={{ marginRight: 5 }} />
            Top-up credits
          </p>
          <p className="billing-audit-kpi-val">{overview?.credits.outstandingBalance ?? 0}</p>
          <p className="meta" style={{ margin: 0 }}>
            +{overview?.credits.totalPurchased ?? 0} bought · −{overview?.credits.totalConsumed ?? 0}{" "}
            used · −{overview?.credits.totalRefunded ?? 0} refunded
          </p>
        </div>

        <div className="panel panel-pad billing-audit-kpi">
          <p className="meta-label">
            <Webhook aria-hidden="true" width={12} height={12} style={{ marginRight: 5 }} />
            Stripe webhooks
          </p>
          <p className="billing-audit-kpi-val">{overview?.webhooks.total ?? 0}</p>
          <p className="meta" style={{ margin: 0 }}>
            {overview?.webhooks.byStatus.processed ?? 0} processed ·{" "}
            {overview?.webhooks.failedLast24h ?? 0} failed (24h)
          </p>
        </div>
      </div>

      {/* Non-secret configuration readiness strip */}
      {overview ? (
        <section className="panel panel-pad" style={{ marginBottom: 18 }}>
          <div className="billing-audit-config-row">
            <div>
              <p className="meta-label" style={{ margin: 0 }}>
                Configuration status (secrets redacted)
              </p>
              <p className="meta" style={{ margin: "4px 0 0" }}>
                Stripe API pinned to <code>{overview.config.stripeApiVersion}</code> · Free{" "}
                {overview.config.freeMonthlyRunLimit}/mo · Pro{" "}
                {overview.config.proMonthlyRunLimit}/mo · Grace{" "}
                {overview.config.pastDueGraceDays}d
              </p>
            </div>
            <div className="billing-audit-flags">
              <span
                className={
                  overview.config.billingEnabled
                    ? "plan-pill plan-pill-pro"
                    : "plan-pill plan-pill-warning"
                }
              >
                {overview.config.billingEnabled ? (
                  <CheckCircle2 aria-hidden="true" width={12} height={12} />
                ) : (
                  <XCircle aria-hidden="true" width={12} height={12} />
                )}
                {overview.config.billingEnabled ? "BILLING_ENABLED=true" : "Dark-launched (false)"}
              </span>
              <span
                className={
                  overview.config.stripeKeyConfigured ? "plan-pill plan-pill-pro" : "plan-pill"
                }
              >
                API key: {overview.config.stripeKeyConfigured ? "set" : "missing"}
              </span>
              <span
                className={
                  overview.config.webhookSecretConfigured ? "plan-pill plan-pill-pro" : "plan-pill"
                }
              >
                Webhook secret: {overview.config.webhookSecretConfigured ? "set" : "missing"}
              </span>
              <span
                className={configuredPrices === 4 ? "plan-pill plan-pill-pro" : "plan-pill"}
              >
                Prices: {configuredPrices}/4 set
              </span>
            </div>
          </div>
        </section>
      ) : null}

      {/* Tab switcher + filter bar */}
      <div className="billing-audit-toolbar">
        <SegmentedControl
          value={tab}
          onValueChange={(next) => {
            if (next === "accounts" || next === "webhooks") {
              setLoading(true);
              setTab(next);
            }
          }}
          aria-label="Billing audit view"
        >
          <SegmentedControlIndicator />
          <SegmentedControlItem value="accounts">Accounts</SegmentedControlItem>
          <SegmentedControlItem value="webhooks">Webhook log</SegmentedControlItem>
        </SegmentedControl>

        {tab === "accounts" ? (
          <div className="billing-audit-filters">
            <Select
              value={planFilter}
              onValueChange={(val) => {
                if (val) {
                  setLoading(true);
                  setPlanFilter(val as "all" | BillingPlanTier);
                }
              }}
            >
              <SelectTrigger className="composer-trigger" aria-label="Filter by plan">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {planFilterOptions.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select
              value={accountStatus}
              onValueChange={(val) => {
                if (val) {
                  setLoading(true);
                  setAccountStatus(val as "all" | BillingSubscriptionStatus);
                }
              }}
            >
              <SelectTrigger className="composer-trigger" aria-label="Filter by status">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {accountStatusOptions.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            <form
              className="billing-audit-search"
              onSubmit={(e) => {
                e.preventDefault();
                setLoading(true);
                setAccountSearch(accountSearchInput);
              }}
            >
              <Search aria-hidden="true" width={14} height={14} />
              <input
                type="search"
                value={accountSearchInput}
                onChange={(e) => setAccountSearchInput(e.target.value)}
                placeholder="Email, name, cus_…, sub_…"
                aria-label="Search billing accounts"
              />
              {accountSearchInput ? (
                <button
                  type="button"
                  className="icon-button"
                  aria-label="Clear search"
                  onClick={() => {
                    setAccountSearchInput("");
                    setAccountSearch("");
                  }}
                >
                  <X aria-hidden="true" width={13} height={13} />
                </button>
              ) : null}
            </form>
          </div>
        ) : (
          <div className="billing-audit-filters">
            <Select
              value={webhookStatus}
              onValueChange={(val) => {
                if (val) {
                  setLoading(true);
                  setWebhookStatus(val as "all" | AdminBillingWebhookStatus);
                }
              }}
            >
              <SelectTrigger className="composer-trigger" aria-label="Filter by webhook status">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {webhookStatusOptions.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select
              value={webhookWindow}
              onValueChange={(val) => {
                if (val) {
                  setLoading(true);
                  setWebhookWindow(val as WindowChoice);
                }
              }}
            >
              <SelectTrigger className="composer-trigger" aria-label="Filter by time window">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="24">Last 24 hours</SelectItem>
                <SelectItem value="168">Last 7 days</SelectItem>
                <SelectItem value="720">Last 30 days</SelectItem>
                <SelectItem value="all">All time</SelectItem>
              </SelectContent>
            </Select>

            <form
              className="billing-audit-search"
              onSubmit={(e) => {
                e.preventDefault();
                setLoading(true);
                setWebhookSearch(webhookSearchInput);
              }}
            >
              <Search aria-hidden="true" width={14} height={14} />
              <input
                type="search"
                value={webhookSearchInput}
                onChange={(e) => setWebhookSearchInput(e.target.value)}
                placeholder="evt_…, event type, customer, error…"
                aria-label="Search webhook events"
              />
              {webhookSearchInput ? (
                <button
                  type="button"
                  className="icon-button"
                  aria-label="Clear search"
                  onClick={() => {
                    setWebhookSearchInput("");
                    setWebhookSearch("");
                  }}
                >
                  <X aria-hidden="true" width={13} height={13} />
                </button>
              ) : null}
            </form>
          </div>
        )}
      </div>

      {/* Data table */}
      <section className="panel" style={{ overflow: "hidden" }}>
        {loading ? (
          <div className="panel-pad" style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <LoaderCircle aria-hidden="true" width={15} height={15} className="spin" />
            <span className="meta">Loading {tab === "accounts" ? "accounts" : "webhook events"}…</span>
          </div>
        ) : tab === "accounts" ? (
          accounts.length === 0 ? (
            <div className="panel-pad">
              <p className="meta" style={{ margin: 0 }}>
                No billing accounts match the current filters.
              </p>
            </div>
          ) : (
            <div className="billing-audit-table-wrap">
              <table className="billing-audit-table">
                <thead>
                  <tr>
                    <th>User</th>
                    <th>Plan</th>
                    <th>Status</th>
                    <th>Usage</th>
                    <th>Top-up credits</th>
                    <th>Stripe IDs</th>
                    <th>Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {accounts.map((acc) => (
                    <tr key={acc.id}>
                      <td>
                        <div className="billing-audit-primary">{acc.userEmail}</div>
                        <div className="meta">
                          {acc.userName || "—"}
                          {acc.userRole === "admin" ? " · Admin" : ""}
                        </div>
                      </td>
                      <td>
                        <span
                          className={
                            acc.planTier === "pro" ? "plan-pill plan-pill-pro" : "plan-pill"
                          }
                        >
                          {acc.planTier === "pro"
                            ? acc.billingInterval === "year"
                              ? "Pro · Annual"
                              : "Pro · Monthly"
                            : "Free"}
                        </span>
                      </td>
                      <td>
                        <span
                          className={tonePillClass(
                            subscriptionStatusTone(
                              acc.subscriptionStatus,
                              acc.cancelAtPeriodEnd,
                            ),
                          )}
                        >
                          {subscriptionStatusLabel(
                            acc.subscriptionStatus,
                            acc.cancelAtPeriodEnd,
                          )}
                        </span>
                      </td>
                      <td className="mono">
                        {acc.runsLimit === null
                          ? `${acc.runsUsed} / ∞`
                          : `${acc.runsUsed} / ${acc.runsLimit}`}
                      </td>
                      <td className="mono">{acc.creditBalance}</td>
                      <td>
                        <div className="mono meta">
                          {acc.stripeCustomerId ?? "—"}
                        </div>
                        {acc.stripeSubscriptionId ? (
                          <div className="mono meta">{acc.stripeSubscriptionId}</div>
                        ) : null}
                      </td>
                      <td className="meta">
                        {acc.updatedAt ? formatTimestamp(acc.updatedAt) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : webhooks.length === 0 ? (
          <div className="panel-pad">
            <p className="meta" style={{ margin: 0 }}>
              No Stripe webhook events recorded for the current filters.
            </p>
          </div>
        ) : (
          <div className="billing-audit-table-wrap">
            <table className="billing-audit-table">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Status</th>
                  <th>Account</th>
                  <th>Received</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {webhooks.map((ev) => (
                  <tr key={ev.eventId}>
                    <td>
                      <div className="billing-audit-primary mono">{ev.eventType}</div>
                      <div className="mono meta">{ev.eventId}</div>
                    </td>
                    <td>
                      <span className={tonePillClass(webhookStatusTone(ev.status))}>
                        {webhookStatusLabel(ev.status)}
                      </span>
                    </td>
                    <td>
                      <div>{ev.userEmail ?? "—"}</div>
                      <div className="mono meta">{ev.stripeCustomerId ?? "—"}</div>
                    </td>
                    <td className="meta">
                      {ev.receivedAt ? formatTimestamp(ev.receivedAt) : "—"}
                    </td>
                    <td>
                      {ev.errorSummary ? (
                        <span className="billing-audit-err">{ev.errorSummary}</span>
                      ) : (
                        <span className="mono meta">sha256:{ev.payloadSha256.slice(0, 12)}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {tab === "accounts" && accountsCursor ? (
        <div className="guard-pagination" style={{ marginTop: 14 }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => handleLoadMoreAccounts(accountsCursor)}
            disabled={loadingMore}
          >
            {loadingMore ? "Loading…" : "Load more accounts"}
          </button>
        </div>
      ) : null}

      {tab === "webhooks" && webhooksCursor ? (
        <div className="guard-pagination" style={{ marginTop: 14 }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => handleLoadMoreWebhooks(webhooksCursor)}
            disabled={loadingMore}
          >
            {loadingMore ? "Loading…" : "Load more webhook events"}
          </button>
        </div>
      ) : null}
      </div>
    </div>
  );
}
