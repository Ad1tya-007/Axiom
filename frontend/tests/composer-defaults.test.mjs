import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  DEFAULT_COMPOSER_SETTINGS,
  applyProfileToComposerDefaults,
  applyTemplateToComposerDefaults,
  clampComposerDefaults,
  composerDefaultsStorageKey,
  persistComposerDefaults,
  readComposerDefaults,
  sanitizeComposerDefaults,
  writeComposerDefaults,
} from "../lib/composer-defaults.ts";
import { RESEARCH_TEMPLATES, findResearchTemplate } from "../lib/research-templates.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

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
    runsUsed: 1,
    runsLimit: 5,
    remainingIncluded: 4,
    creditBalance: 0,
    totalAvailable: 4,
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

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return data.has(key) ? data.get(key) : null;
    },
    setItem(key, value) {
      data.set(key, String(value));
    },
  };
}

test("built-in research templates cover the four curated starting points", () => {
  assert.equal(RESEARCH_TEMPLATES.length, 4);
  assert.deepEqual(
    RESEARCH_TEMPLATES.map((template) => template.title),
    [
      "Technical Architecture Deep Dive",
      "Academic Literature Review",
      "Competitive Landscape",
      "Risk & Due Diligence",
    ],
  );
  for (const template of RESEARCH_TEMPLATES) {
    assert.ok(template.samplePrompt.length > 12);
    assert.ok(template.synthesisGuidance.length > 20);
    assert.ok(["survey", "standard", "deep"].includes(template.depth));
    assert.ok(["open-web", "primary", "mixed"].includes(template.sources));
    assert.ok(["tight", "standard", "extended"].includes(template.budget));
  }
  assert.equal(findResearchTemplate("academic-literature")?.sources, "primary");
  assert.equal(findResearchTemplate("missing"), undefined);
});

test("sanitizeComposerDefaults rejects invalid enums and normalizes domain lists", () => {
  const sanitized = sanitizeComposerDefaults({
    depth: "infinite",
    sources: "primary",
    budget: "extended",
    model: "gpt-4.1",
    requirePlanApproval: false,
    allowedDomains: [" PostgreSQL.org ", "postgresql.org", "arxiv.org"],
    blockedDomains: ["reddit.com", 12, ""],
    synthesisGuidance: "  Cite primary specs.  ",
  });
  assert.equal(sanitized.depth, DEFAULT_COMPOSER_SETTINGS.depth);
  assert.equal(sanitized.sources, "primary");
  assert.equal(sanitized.budget, "extended");
  assert.equal(sanitized.model, "gpt-4.1");
  assert.equal(sanitized.requirePlanApproval, false);
  assert.deepEqual(sanitized.allowedDomains, ["postgresql.org", "arxiv.org"]);
  assert.deepEqual(sanitized.blockedDomains, ["reddit.com"]);
  assert.equal(sanitized.synthesisGuidance, "Cite primary specs.");
});

test("clampComposerDefaults downgrades disallowed model and budget for Free entitlements", () => {
  const { defaults, clampedFields } = clampComposerDefaults(
    {
      ...DEFAULT_COMPOSER_SETTINGS,
      model: "gpt-4.1",
      budget: "extended",
      depth: "deep",
    },
    freeSummary,
  );
  assert.equal(defaults.model, "gpt-4.1-mini");
  assert.equal(defaults.budget, "standard");
  assert.equal(defaults.depth, "deep");
  assert.deepEqual(clampedFields, ["model", "budget"]);
});

test("templates and saved profiles apply domain rules, then clamp to current entitlements", () => {
  const architecture = findResearchTemplate("technical-architecture");
  assert.ok(architecture);
  const appliedTemplate = applyTemplateToComposerDefaults(
    DEFAULT_COMPOSER_SETTINGS,
    architecture,
    freeSummary,
  );
  assert.equal(appliedTemplate.defaults.depth, "deep");
  assert.equal(appliedTemplate.defaults.sources, "primary");
  assert.equal(appliedTemplate.defaults.budget, "standard");
  assert.deepEqual(appliedTemplate.defaults.blockedDomains, [
    "medium.com",
    "reddit.com",
    "quora.com",
  ]);
  assert.match(appliedTemplate.defaults.synthesisGuidance, /failure modes/);

  const appliedProfile = applyProfileToComposerDefaults(
    DEFAULT_COMPOSER_SETTINGS,
    {
      id: "profile-1",
      name: "Primary Docs Only",
      description: null,
      allowedDomains: ["postgresql.org"],
      blockedDomains: ["medium.com"],
      defaultDepth: "survey",
      defaultSources: "primary",
      defaultBudget: "extended",
      defaultModel: "gpt-4o",
      requirePlanApproval: false,
      synthesisGuidance: "Prefer official docs.",
      createdAt: "2026-12-22T00:00:00Z",
      updatedAt: "2026-12-22T00:00:00Z",
    },
    freeSummary,
  );
  assert.equal(appliedProfile.defaults.depth, "survey");
  assert.equal(appliedProfile.defaults.sources, "primary");
  assert.equal(appliedProfile.defaults.budget, "standard");
  assert.equal(appliedProfile.defaults.model, "gpt-4o-mini");
  assert.equal(appliedProfile.defaults.requirePlanApproval, false);
  assert.deepEqual(appliedProfile.defaults.allowedDomains, ["postgresql.org"]);
  assert.equal(appliedProfile.defaults.synthesisGuidance, "Prefer official docs.");
});

test("composer defaults persist per user and survive reload-shaped reads", () => {
  const storage = memoryStorage();
  const userA = "user-a";
  const userB = "user-b";
  writeComposerDefaults(
    storage,
    {
      ...DEFAULT_COMPOSER_SETTINGS,
      depth: "deep",
      sources: "primary",
      budget: "tight",
      model: "gpt-4.1-mini",
      requirePlanApproval: false,
      allowedDomains: ["arxiv.org"],
      blockedDomains: ["reddit.com"],
      synthesisGuidance: "Highlight replication gaps.",
    },
    userA,
  );

  const restored = readComposerDefaults(storage, userA);
  assert.equal(restored.depth, "deep");
  assert.equal(restored.sources, "primary");
  assert.equal(restored.budget, "tight");
  assert.equal(restored.model, "gpt-4.1-mini");
  assert.equal(restored.requirePlanApproval, false);
  assert.deepEqual(restored.allowedDomains, ["arxiv.org"]);
  assert.deepEqual(restored.blockedDomains, ["reddit.com"]);
  assert.equal(restored.synthesisGuidance, "Highlight replication gaps.");

  const otherUser = readComposerDefaults(storage, userB);
  assert.deepEqual(otherUser, DEFAULT_COMPOSER_SETTINGS);
  assert.notEqual(composerDefaultsStorageKey(userA), composerDefaultsStorageKey(userB));
});

test("research composer, welcome templates, and plan approval profile wiring exist", () => {
  const composer = fs.readFileSync(
    path.join(frontendRoot, "features/research/PromptComposer.tsx"),
    "utf8",
  );
  assert.match(composer, /RESEARCH_TEMPLATES/);
  assert.match(composer, /saveGuardrailProfile/);
  assert.match(composer, /editGuardrailProfile/);
  assert.match(composer, /removeGuardrailProfile/);
  assert.match(composer, /persistComposerDefaults/);
  assert.match(composer, /synthesisGuidance/);
  assert.match(composer, /clampComposerDefaults/);

  const home = fs.readFileSync(
    path.join(frontendRoot, "features/research/ResearchHome.tsx"),
    "utf8",
  );
  assert.match(home, /Start from a research template/);
  assert.match(home, /axiom-apply-research-template/);

  const plan = fs.readFileSync(
    path.join(frontendRoot, "features/graph/PlanApprovalPanel.tsx"),
    "utf8",
  );
  assert.match(plan, /Apply saved guardrail profile/);
  assert.match(plan, /profile.allowedDomains/);
  assert.match(plan, /profile.blockedDomains/);
});

test("persistComposerDefaults is a no-op without a window storage target", () => {
  persistComposerDefaults("user-a", DEFAULT_COMPOSER_SETTINGS);
});
