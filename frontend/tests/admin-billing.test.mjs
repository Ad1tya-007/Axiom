import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  buildAdminBillingAccountsQueryString,
  buildAdminBillingWebhooksQueryString,
  countConfiguredPrices,
  subscriptionStatusTone,
  webhookStatusLabel,
  webhookStatusTone,
} from "../lib/admin-billing.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

test("admin billing query string builders encode filters cleanly", () => {
  assert.equal(buildAdminBillingAccountsQueryString({}), "");
  assert.equal(
    buildAdminBillingAccountsQueryString({
      limit: 25,
      planTier: "pro",
      status: "past_due",
      q: "  alice@example.com  ",
      cursor: "abc123",
    }),
    "?limit=25&cursor=abc123&planTier=pro&status=past_due&q=alice%40example.com",
  );

  assert.equal(buildAdminBillingWebhooksQueryString({}), "");
  assert.equal(
    buildAdminBillingWebhooksQueryString({
      limit: 50,
      status: "failed",
      eventType: "invoice.payment_failed",
      sinceHours: 24,
      q: "evt_1",
    }),
    "?limit=50&status=failed&eventType=invoice.payment_failed&q=evt_1&sinceHours=24",
  );
});

test("admin billing status tones and price readiness counter behave accurately", () => {
  assert.equal(webhookStatusLabel("processed"), "Processed");
  assert.equal(webhookStatusTone("processed"), "success");
  assert.equal(webhookStatusTone("failed"), "danger");
  assert.equal(webhookStatusTone("processing"), "warning");
  assert.equal(webhookStatusTone("ignored"), "neutral");

  assert.equal(subscriptionStatusTone("active", false), "success");
  assert.equal(subscriptionStatusTone("active", true), "warning");
  assert.equal(subscriptionStatusTone("past_due", false), "danger");
  assert.equal(subscriptionStatusTone("free", false), "neutral");

  assert.equal(
    countConfiguredPrices({
      billingEnabled: true,
      stripeApiVersion: "2026-12-16.endive",
      stripeKeyConfigured: true,
      webhookSecretConfigured: true,
      proMonthlyConfigured: true,
      proAnnualConfigured: true,
      packSmallConfigured: true,
      packLargeConfigured: false,
      freeMonthlyRunLimit: 5,
      proMonthlyRunLimit: 50,
      pastDueGraceDays: 3,
    }),
    3,
  );
});

test("/admin/billing page is wrapped in RequireAdmin and wired into admin nav", () => {
  const pageSrc = fs.readFileSync(
    path.join(frontendRoot, "app/admin/billing/page.tsx"),
    "utf8",
  );
  assert.match(pageSrc, /RequireAdmin/);
  assert.match(pageSrc, /BillingAuditScreen/);

  const navSrc = fs.readFileSync(
    path.join(frontendRoot, "components/shell/nav.ts"),
    "utf8",
  );
  assert.match(navSrc, /\/admin\/billing/);
  assert.match(navSrc, /adminOnly:\s*true/);
});
