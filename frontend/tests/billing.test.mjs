import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  formatUsdCents,
  isBudgetLockedForBilling,
  isModelLockedForBilling,
  planBadgeLabel,
  remainingRunsCopy,
  subscriptionStatusLabel,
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

test("pricing route and Settings billing wiring exist", () => {
  const pricingPage = fs.readFileSync(path.join(frontendRoot, "app/pricing/page.tsx"), "utf8");
  assert.match(pricingPage, /PricingCatalogSection/);

  const settingsScreen = fs.readFileSync(
    path.join(frontendRoot, "features/settings/SettingsScreen.tsx"),
    "utf8",
  );
  assert.match(settingsScreen, /BillingSection/);
});
