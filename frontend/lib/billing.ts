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

export const TOOL_CALL_CAPS = {
  tight: 12,
  standard: 30,
  extended: 60,
} as const;

export function toolCallCapForBudget(budget: RunConfig["budget"]): number {
  return TOOL_CALL_CAPS[budget] ?? TOOL_CALL_CAPS.standard;
}

export type ComposerCostBand = "low" | "moderate" | "high" | "highest";
export type ComposerLatencyBand = "fast" | "typical" | "slow" | "slowest";

export type ComposerPreviewInput = {
  depth: RunConfig["depth"];
  model: ModelId;
  budget: RunConfig["budget"];
  seedCount: number;
  summary: BillingSummary | null;
  startLabel?: string;
};

export type ComposerPrimaryActionKind =
  | "start"
  | "use-credit"
  | "upgrade"
  | "update-payment";

export type ComposerPrimaryAction = {
  kind: ComposerPrimaryActionKind;
  label: string;
  href: string | null;
  blocksSubmit: boolean;
};

export type ComposerPreview = {
  toolCallCap: number;
  remainingIncluded: number | null;
  creditBalance: number | null;
  unlimited: boolean;
  billingEnforced: boolean;
  remainingRunsLabel: string;
  creditBalanceLabel: string;
  toolCallCapLabel: string;
  seedLabel: string | null;
  costBand: ComposerCostBand;
  latencyBand: ComposerLatencyBand;
  costLatencyLabel: string;
  lockedWarnings: string[];
  quotaNote: string | null;
  consumesCredit: boolean;
  exhaustsIncludedQuota: boolean;
  exhaustsAvailableQuota: boolean;
  primaryAction: ComposerPrimaryAction;
  shortCopy: string;
};

const COST_BAND_LABEL: Record<ComposerCostBand, string> = {
  low: "Low cost",
  moderate: "Moderate cost",
  high: "High cost",
  highest: "Highest cost",
};

const LATENCY_BAND_LABEL: Record<ComposerLatencyBand, string> = {
  fast: "Fast",
  typical: "Typical latency",
  slow: "Slow",
  slowest: "Slowest",
};

function composerSpendScore(input: {
  depth: RunConfig["depth"];
  model: ModelId;
  budget: RunConfig["budget"];
  seedCount: number;
}): number {
  let score = 0;
  if (input.model === "gpt-4.1-mini") score += 1;
  else if (input.model === "gpt-4o") score += 2;
  else if (input.model === "gpt-4.1") score += 3;
  if (input.depth === "standard") score += 1;
  else if (input.depth === "deep") score += 2;
  if (input.budget === "standard") score += 1;
  else if (input.budget === "extended") score += 2;
  if (input.seedCount > 0) score += 1;
  if (input.seedCount >= 4) score += 1;
  return score;
}

export function qualitativeCostLatency(input: {
  depth: RunConfig["depth"];
  model: ModelId;
  budget: RunConfig["budget"];
  seedCount: number;
}): {
  costBand: ComposerCostBand;
  latencyBand: ComposerLatencyBand;
  label: string;
} {
  const score = composerSpendScore(input);
  const costBand: ComposerCostBand =
    score <= 1 ? "low" : score <= 3 ? "moderate" : score <= 5 ? "high" : "highest";
  const latencyBand: ComposerLatencyBand =
    score <= 1 ? "fast" : score <= 3 ? "typical" : score <= 5 ? "slow" : "slowest";
  return {
    costBand,
    latencyBand,
    label: `${COST_BAND_LABEL[costBand]} · ${LATENCY_BAND_LABEL[latencyBand]}`,
  };
}

function creditLabel(count: number): string {
  return `${count} top-up ${count === 1 ? "credit" : "credits"}`;
}

export function buildComposerPreview(input: ComposerPreviewInput): ComposerPreview {
  const seedCount = Math.max(0, input.seedCount);
  const toolCallCap = toolCallCapForBudget(input.budget);
  const bands = qualitativeCostLatency({
    depth: input.depth,
    model: input.model,
    budget: input.budget,
    seedCount,
  });
  const summary = input.summary;
  const billingEnforced = Boolean(
    summary && summary.billingEnabled && !summary.usage.unlimited,
  );
  const remainingIncluded = billingEnforced
    ? (summary?.usage.remainingIncluded ?? 0)
    : null;
  const creditBalance = summary ? summary.usage.creditBalance : null;
  const unlimited = Boolean(summary?.usage.unlimited) || !summary?.billingEnabled;
  const startLabel = input.startLabel ?? "Start research";

  const lockedWarnings: string[] = [];
  if (isModelLockedForBilling(input.model, summary)) {
    lockedWarnings.push(`${input.model} requires Pro`);
  }
  if (isBudgetLockedForBilling(input.budget, summary)) {
    lockedWarnings.push(
      `${input.budget === "extended" ? "Extended" : input.budget} ${toolCallCap}-call budget requires Pro`,
    );
  }

  let remainingRunsLabel = "Quota unavailable";
  let creditBalanceLabel = "Credits unavailable";
  if (!summary) {
    remainingRunsLabel = "Checking quota…";
    creditBalanceLabel = "Checking credits…";
  } else if (!summary.billingEnabled) {
    remainingRunsLabel = "Quota enforcement off";
    creditBalanceLabel = creditLabel(summary.usage.creditBalance);
  } else if (summary.usage.unlimited) {
    remainingRunsLabel = "Unlimited runs";
    creditBalanceLabel = creditLabel(summary.usage.creditBalance);
  } else {
    const remaining = remainingIncluded ?? 0;
    const limit = summary.usage.runsLimit ?? 0;
    remainingRunsLabel = `${remaining} of ${limit} monthly runs left`;
    creditBalanceLabel = creditLabel(summary.usage.creditBalance);
  }

  const consumesCredit = Boolean(
    billingEnforced && (remainingIncluded ?? 0) <= 0 && (creditBalance ?? 0) > 0,
  );
  const exhaustsIncludedQuota = Boolean(
    billingEnforced && remainingIncluded === 1,
  );
  const exhaustsAvailableQuota = Boolean(
    billingEnforced &&
      (((remainingIncluded ?? 0) <= 0 && (creditBalance ?? 0) <= 1) ||
        remainingIncluded === 1),
  );

  let quotaNote: string | null = null;
  if (summary?.pastDueBlocked && billingEnforced) {
    quotaNote = "New runs are paused until the past-due payment method is updated.";
  } else if (lockedWarnings.length > 0) {
    quotaNote = lockedWarnings.join(". ") + ".";
  } else if (billingEnforced && (remainingIncluded ?? 0) <= 0 && (creditBalance ?? 0) <= 0) {
    quotaNote = "No included runs or top-up credits remain.";
  } else if (consumesCredit && (creditBalance ?? 0) === 1) {
    quotaNote = "This run uses your last top-up credit.";
  } else if (consumesCredit) {
    quotaNote = "Included runs are used up. This run consumes 1 top-up credit.";
  } else if (exhaustsIncludedQuota) {
    quotaNote = "This run uses your last included monthly run.";
  }

  let primaryAction: ComposerPrimaryAction = {
    kind: "start",
    label: startLabel,
    href: null,
    blocksSubmit: false,
  };
  if (summary?.pastDueBlocked && billingEnforced) {
    primaryAction = {
      kind: "update-payment",
      label: "Update payment to start",
      href: "/settings#billing",
      blocksSubmit: true,
    };
  } else if (lockedWarnings.length > 0) {
    primaryAction = {
      kind: "upgrade",
      label: "Upgrade to start",
      href: "/pricing",
      blocksSubmit: true,
    };
  } else if (billingEnforced && (remainingIncluded ?? 0) <= 0 && (creditBalance ?? 0) <= 0) {
    primaryAction = {
      kind: "upgrade",
      label: "Upgrade to start",
      href: "/pricing",
      blocksSubmit: true,
    };
  } else if (consumesCredit) {
    primaryAction = {
      kind: "use-credit",
      label: "Use top-up credit",
      href: null,
      blocksSubmit: false,
    };
  }

  const seedLabel =
    seedCount > 0 ? `${seedCount} seed${seedCount === 1 ? "" : "s"}` : null;
  const shortParts = [
    `${toolCallCap}-call cap`,
    bands.label,
    remainingRunsLabel,
  ];
  if (summary) shortParts.push(creditBalanceLabel);
  if (seedLabel) shortParts.push(seedLabel);

  return {
    toolCallCap,
    remainingIncluded,
    creditBalance,
    unlimited,
    billingEnforced,
    remainingRunsLabel,
    creditBalanceLabel,
    toolCallCapLabel: `${toolCallCap}-call cap`,
    seedLabel,
    costBand: bands.costBand,
    latencyBand: bands.latencyBand,
    costLatencyLabel: bands.label,
    lockedWarnings,
    quotaNote,
    consumesCredit,
    exhaustsIncludedQuota,
    exhaustsAvailableQuota,
    primaryAction,
    shortCopy: shortParts.join(" · "),
  };
}
