import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  buildGuardEventsQueryString,
  decisionBadgeStatus,
  decisionLabel,
  formatConfidence,
  formatLatencyMs,
  formatReason,
  layerLabel,
  shortHash,
} from "../lib/guard-events.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

test("buildGuardEventsQueryString encodes active filters and omits blank fields", () => {
  assert.equal(buildGuardEventsQueryString(), "");
  assert.equal(buildGuardEventsQueryString({ decision: "", layer: "", q: "   " }), "");
  assert.equal(
    buildGuardEventsQueryString({
      limit: 50,
      decision: "reject",
      layer: "llm_gate",
      reason: "too_vague",
      q: "abc123",
      sinceHours: 168,
      cursor: "cur-1",
    }),
    "?limit=50&cursor=cur-1&decision=reject&layer=llm_gate&reason=too_vague&q=abc123&sinceHours=168",
  );
});

test("guard event display formatters handle all decisions, layers, hashes, and metrics", () => {
  assert.equal(decisionLabel("allow"), "Allowed");
  assert.equal(decisionLabel("reject"), "Rejected");
  assert.equal(decisionLabel("shadow_reject"), "Shadow reject");
  assert.equal(decisionLabel("error_reject"), "Error (blocked)");
  assert.equal(decisionBadgeStatus("allow"), "completed");
  assert.equal(decisionBadgeStatus("reject"), "failed");
  assert.equal(decisionBadgeStatus("shadow_reject"), "awaiting_review");

  assert.equal(layerLabel("deterministic"), "Layer 1 · Deterministic");
  assert.equal(layerLabel("llm_gate"), "Layer 2 · LLM gate");
  assert.equal(layerLabel("rate_limit"), "Rate limit");
  assert.equal(layerLabel("secondary_input"), "Layer 3 · Secondary input");

  assert.equal(formatReason("prompt_injection"), "Prompt injection");
  assert.equal(formatReason("too_vague"), "Too vague");
  assert.equal(formatReason(""), "—");

  assert.equal(shortHash("abcdef0123456789abcdef"), "abcdef012345");
  assert.equal(formatConfidence(0.924), "92%");
  assert.equal(formatConfidence(null), "—");
  assert.equal(formatLatencyMs(42), "42 ms");
  assert.equal(formatLatencyMs(1500), "1.5 s");
});

test("admin guardrails page, proxy matcher, nav item, and command palette enforce admin RBAC", () => {
  const pageSource = fs.readFileSync(
    path.join(frontendRoot, "app/admin/guardrails/page.tsx"),
    "utf8",
  );
  assert.match(pageSource, /RequireAdmin/);
  assert.match(pageSource, /GuardEventsScreen/);

  const proxySource = fs.readFileSync(path.join(frontendRoot, "proxy.ts"), "utf8");
  assert.match(proxySource, /"\/admin\/:path\*"/);

  const navSource = fs.readFileSync(path.join(frontendRoot, "components/shell/nav.ts"), "utf8");
  assert.match(navSource, /href:\s*"\/admin\/guardrails"/);

  const paletteSource = fs.readFileSync(
    path.join(frontendRoot, "components/shell/CommandPalette.tsx"),
    "utf8",
  );
  assert.match(paletteSource, /guardrails:\s*"\/admin\/guardrails"/);
});
