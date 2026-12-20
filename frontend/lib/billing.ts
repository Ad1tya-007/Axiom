import type {
  BillingCatalog,
  BillingSubscriptionStatus,
  BillingSummary,
  ModelId,
  RunConfig,
} from "./types";

export const DEFAULT_BILLING_CATALOG: BillingCatalog = {
  billingEnabled: false,
  currency: "usd",
  plans: [
    {
      tier: "free",
      name: "Free",
      description:
        "Private research workspace to test durable DAG runs and approval gates.",
      monthlyRuns: 5,
      monthlyPriceCents: 0,
      annualPriceCents: 0,
      annualSavingsPercent: 0,
      allowedModels: ["gpt-4o-mini", "gpt-4.1-mini"],
      allowedBudgets: ["tight", "standard"],
      allowedDepths: ["survey", "standard", "deep"],
      monthlyAvailable: true,
      annualAvailable: false,
      features: [
        "5 research runs per month",
        "Fast mini models (gpt-4o-mini, gpt-4.1-mini)",
        "Tight (12) and Standard (30) tool-call budgets",
        "Two-stage plan & evidence approval gates",
        "Markdown report & JSON trace exports",
      ],
    },
    {
      tier: "pro",
      name: "Pro",
      description:
        "High-capacity research with flagship models and extended tool budgets.",
      monthlyRuns: 50,
      monthlyPriceCents: 1900,
      annualPriceCents: 19000,
      annualSavingsPercent: 17,
      allowedModels: ["gpt-4o-mini", "gpt-4.1-mini", "gpt-4o", "gpt-4.1"],
      allowedBudgets: ["tight", "standard", "extended"],
      allowedDepths: ["survey", "standard", "deep"],
      monthlyAvailable: false,
      annualAvailable: false,
      features: [
        "50 research runs per billing period",
        "All models including gpt-4o and gpt-4.1",
        "Extended tool-call budget (up to 60 calls per run)",
        "Priority self-serve invoices & billing portal",
        "Compatible with never-expiring top-up run packs",
      ],
    },
  ],
  packs: [
    {
      code: "pack_small",
      name: "20-Run Pack",
      runs: 20,
      priceCents: 900,
      currency: "usd",
      available: false,
      neverExpires: true,
    },
    {
      code: "pack_large",
      name: "50-Run Pack",
      runs: 50,
      priceCents: 1900,
      currency: "usd",
      available: false,
      neverExpires: true,
    },
  ],
};

export function formatUsdCents(cents: number): string {
  const safe = Number.isFinite(cents) ? Math.max(0, cents) : 0;
  if (safe % 100 === 0) {
    return `$${Math.round(safe / 100)}`;
  }
  return `$${(safe / 100).toFixed(2)}`;
}

export function usagePercentage(
  runsUsed: number,
  runsLimit: number | null,
): number {
  if (runsLimit === null || runsLimit <= 0) return 0;
  return Math.min(100, Math.max(0, Math.round((runsUsed / runsLimit) * 100)));
}

export function planBadgeLabel(
  summary: Pick<BillingSummary, "planTier" | "effectiveTier" | "billingInterval"> | null,
  isAdmin: boolean,
): string {
  if (isAdmin || summary?.effectiveTier === "admin") return "Admin · Unlimited";
  if (!summary) return "Free";
  if (summary.effectiveTier === "unlimited") return "Unlimited (Preview)";
  if (summary.planTier === "pro") {
    if (summary.billingInterval === "year") return "Pro · Annual";
    if (summary.billingInterval === "month") return "Pro · Monthly";
    return "Pro";
  }
  return "Free";
}

export function subscriptionStatusLabel(
  status: BillingSubscriptionStatus,
  cancelAtPeriodEnd: boolean,
): string {
  if (status === "active" && cancelAtPeriodEnd) return "Canceling at period end";
  switch (status) {
    case "active":
      return "Active";
    case "trialing":
      return "Trialing";
    case "past_due":
      return "Payment past due";
    case "canceled":
      return "Canceled";
    case "unpaid":
      return "Unpaid";
    case "incomplete":
    case "incomplete_expired":
      return "Incomplete";
    case "paused":
      return "Paused";
    default:
      return "Free tier";
  }
}

export function isModelLockedForBilling(
  model: ModelId,
  summary: BillingSummary | null,
): boolean {
  if (!summary || !summary.billingEnabled || summary.usage.unlimited) return false;
  return !summary.entitlements.allowedModels.includes(model);
}

export function isBudgetLockedForBilling(
  budget: RunConfig["budget"],
  summary: BillingSummary | null,
): boolean {
  if (!summary || !summary.billingEnabled || summary.usage.unlimited) return false;
  return !summary.entitlements.allowedBudgets.includes(budget);
}

export function remainingRunsCopy(summary: BillingSummary | null): string | null {
  if (!summary || !summary.billingEnabled || summary.usage.unlimited) return null;
  const remaining = summary.usage.remainingIncluded ?? 0;
  const limit = summary.usage.runsLimit ?? 0;
  const credits = summary.usage.creditBalance;
  const base = `${remaining} of ${limit} monthly runs left`;
  if (credits > 0) {
    return `${base} · +${credits} top-up ${credits === 1 ? "credit" : "credits"}`;
  }
  return base;
}
