import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  buildComposerPreview,
  formatUsdCents,
  isBudgetLockedForBilling,
  isModelLockedForBilling,
  planBadgeLabel,
  qualitativeCostLatency,
  remainingRunsCopy,
  subscriptionStatusLabel,
  toolCallCapForBudget,
  usagePercentage,
} from "../lib/billing.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

test("billing formatting, usage percentage, and badge helpers work across Free, Pro, and Admin", () => {
  assert.equal(formatUsdCents(0), "$0");
  assert.equal(formatUsdCents(1900), "$19");
  assert.equal(formatUsdCents(1950), "$19.50");

  assert.equal(usagePercentage(0, 5), 0);
  assert.equal(usagePercentage(3, 5), 60);
  assert.equal(usagePercentage(9, 5), 100);
  assert.equal(usagePercentage(10, null), 0);

  assert.equal(
    planBadgeLabel({ planTier: "free", effectiveTier: "free", billingInterval: null }, false),
    "Free",
  );
  assert.equal(
    planBadgeLabel({ planTier: "pro", effectiveTier: "pro", billingInterval: "month" }, false),
    "Pro · Monthly",
  );
  assert.equal(
    planBadgeLabel({ planTier: "pro", effectiveTier: "pro", billingInterval: "year" }, false),
    "Pro · Annual",
  );
  assert.equal(
    planBadgeLabel({ planTier: "free", effectiveTier: "admin", billingInterval: null }, true),
    "Admin · Unlimited",
  );

  assert.equal(subscriptionStatusLabel("active", false), "Active");
  assert.equal(subscriptionStatusLabel("active", true), "Canceling at period end");
  assert.equal(subscriptionStatusLabel("past_due", false), "Payment past due");
  assert.equal(subscriptionStatusLabel("free", false), "Free tier");
});

test("model/budget gating and remainingRunsCopy respect billingEnabled and top-up credits", () => {
  const freeSummary = {
    billingEnabled: true,
    planTier: "free",
    effectiveTier: "free",
    billingInterval: null,
    subscriptionStatus: "free",
    cancelAtPeriodEnd: false,
    canceledAt: null,
    currentPeriodStart: "2026-12-01T00:00:00Z",
    currentPeriodEnd: "2027-01-01T00:00:00Z",
    paymentFailedAt: null,
    pastDueGraceActive: false,
    pastDueBlocked: false,
    graceEndsAt: null,
    canManageBilling: false,
    usage: {
      runsUsed: 2,
      runsLimit: 5,
      remainingIncluded: 3,
      creditBalance: 20,
      totalAvailable: 23,
      unlimited: false,
      periodStart: "2026-12-01T00:00:00Z",
      periodEnd: "2027-01-01T00:00:00Z",
    },
    entitlements: {
      allowedModels: ["gpt-4o-mini", "gpt-4.1-mini"],
      allowedBudgets: ["tight", "standard"],
      allowedDepths: ["survey", "standard", "deep"],
    },
  };

  assert.equal(isModelLockedForBilling("gpt-4o-mini", freeSummary), false);
  assert.equal(isModelLockedForBilling("gpt-4.1", freeSummary), true);
  assert.equal(isBudgetLockedForBilling("standard", freeSummary), false);
  assert.equal(isBudgetLockedForBilling("extended", freeSummary), true);
  assert.equal(
    remainingRunsCopy(freeSummary),
    "3 of 5 monthly runs left · +20 top-up credits",
  );

  // When billing is disabled, nothing is locked and no quota pill is displayed.
  const disabledSummary = { ...freeSummary, billingEnabled: false };
  assert.equal(isModelLockedForBilling("gpt-4.1", disabledSummary), false);
  assert.equal(isBudgetLockedForBilling("extended", disabledSummary), false);
  assert.equal(remainingRunsCopy(disabledSummary), null);
});

test("composer preview reports caps, bands, quota, and primary action changes", () => {
  assert.equal(toolCallCapForBudget("tight"), 12);
  assert.equal(toolCallCapForBudget("standard"), 30);
  assert.equal(toolCallCapForBudget("extended"), 60);

  const cheap = qualitativeCostLatency({
    depth: "survey",
    model: "gpt-4o-mini",
    budget: "tight",
    seedCount: 0,
  });
  assert.equal(cheap.costBand, "low");
  assert.equal(cheap.latencyBand, "fast");

  const expensive = qualitativeCostLatency({
    depth: "deep",
    model: "gpt-4.1",
    budget: "extended",
    seedCount: 4,
  });
  assert.equal(expensive.costBand, "highest");
  assert.equal(expensive.latencyBand, "slowest");

  const freeSummary = {
    billingEnabled: true,
    planTier: "free",
    effectiveTier: "free",
    billingInterval: null,
    subscriptionStatus: "free",
    cancelAtPeriodEnd: false,
    canceledAt: null,
    currentPeriodStart: "2026-12-01T00:00:00Z",
    currentPeriodEnd: "2027-01-01T00:00:00Z",
    paymentFailedAt: null,
    pastDueGraceActive: false,
    pastDueBlocked: false,
    graceEndsAt: null,
    canManageBilling: false,
    usage: {
      runsUsed: 2,
      runsLimit: 5,
      remainingIncluded: 3,
      creditBalance: 2,
      totalAvailable: 5,
      unlimited: false,
      periodStart: "2026-12-01T00:00:00Z",
      periodEnd: "2027-01-01T00:00:00Z",
    },
    entitlements: {
      allowedModels: ["gpt-4o-mini", "gpt-4.1-mini"],
      allowedBudgets: ["tight", "standard"],
      allowedDepths: ["survey", "standard", "deep"],
    },
  };

  const healthy = buildComposerPreview({
    depth: "standard",
    model: "gpt-4o-mini",
    budget: "standard",
    seedCount: 1,
    summary: freeSummary,
  });
  assert.equal(healthy.toolCallCap, 30);
  assert.equal(healthy.remainingRunsLabel, "3 of 5 monthly runs left");
  assert.equal(healthy.creditBalanceLabel, "2 top-up credits");
  assert.equal(healthy.seedLabel, "1 seed");
  assert.equal(healthy.primaryAction.kind, "start");
  assert.equal(healthy.primaryAction.label, "Start research");
  assert.match(healthy.shortCopy, /30-call cap/);
  assert.match(healthy.shortCopy, /2 top-up credits/);

  const locked = buildComposerPreview({
    depth: "deep",
    model: "gpt-4.1",
    budget: "extended",
    seedCount: 0,
    summary: freeSummary,
  });
  assert.deepEqual(locked.lockedWarnings, [
    "gpt-4.1 requires Pro",
    "Extended 60-call budget requires Pro",
  ]);
  assert.equal(locked.primaryAction.kind, "upgrade");
  assert.equal(locked.primaryAction.label, "Upgrade to start");
  assert.equal(locked.primaryAction.blocksSubmit, true);

  const lastIncluded = buildComposerPreview({
    depth: "survey",
    model: "gpt-4o-mini",
    budget: "tight",
    seedCount: 0,
    summary: {
      ...freeSummary,
      usage: { ...freeSummary.usage, remainingIncluded: 1, creditBalance: 0 },
    },
  });
  assert.equal(lastIncluded.exhaustsIncludedQuota, true);
  assert.equal(lastIncluded.quotaNote, "This run uses your last included monthly run.");
  assert.equal(lastIncluded.primaryAction.kind, "start");

  const creditRun = buildComposerPreview({
    depth: "standard",
    model: "gpt-4o-mini",
    budget: "standard",
    seedCount: 0,
    summary: {
      ...freeSummary,
      usage: { ...freeSummary.usage, remainingIncluded: 0, creditBalance: 2 },
    },
    startLabel: "Start follow-up",
  });
  assert.equal(creditRun.consumesCredit, true);
  assert.equal(creditRun.primaryAction.kind, "use-credit");
  assert.equal(creditRun.primaryAction.label, "Use top-up credit");
  assert.equal(creditRun.primaryAction.blocksSubmit, false);

  const exhausted = buildComposerPreview({
    depth: "standard",
    model: "gpt-4o-mini",
    budget: "standard",
    seedCount: 0,
    summary: {
      ...freeSummary,
      usage: { ...freeSummary.usage, remainingIncluded: 0, creditBalance: 0 },
    },
  });
  assert.equal(exhausted.primaryAction.kind, "upgrade");
  assert.equal(exhausted.primaryAction.label, "Upgrade to start");
  assert.equal(exhausted.quotaNote, "No included runs or top-up credits remain.");

  const disabled = buildComposerPreview({
    depth: "deep",
    model: "gpt-4.1",
    budget: "extended",
    seedCount: 0,
    summary: { ...freeSummary, billingEnabled: false },
  });
  assert.equal(disabled.billingEnforced, false);
  assert.equal(disabled.remainingRunsLabel, "Quota enforcement off");
  assert.equal(disabled.primaryAction.kind, "start");
  assert.deepEqual(disabled.lockedWarnings, []);
});

test("composer preview is wired into research and follow-up composers", () => {
  const promptComposer = fs.readFileSync(
    path.join(frontendRoot, "features/research/PromptComposer.tsx"),
    "utf8",
  );
  const followUpComposer = fs.readFileSync(
    path.join(frontendRoot, "features/report/FollowUpComposer.tsx"),
    "utf8",
  );
  assert.match(promptComposer, /ComposerCostPreview/);
  assert.match(promptComposer, /buildComposerPreview/);
  assert.match(followUpComposer, /ComposerCostPreview/);
  assert.match(followUpComposer, /compact/);
});

test("pricing route and Settings billing wiring exist", () => {
  const pricingPage = fs.readFileSync(path.join(frontendRoot, "app/pricing/page.tsx"), "utf8");
  assert.match(pricingPage, /PricingCatalogSection/);

  const settingsScreen = fs.readFileSync(
    path.join(frontendRoot, "features/settings/SettingsScreen.tsx"),
    "utf8",
  );
  assert.match(settingsScreen, /BillingSection/);
});
