import assert from "node:assert/strict";
import test from "node:test";

import {
  formatAuditDetails,
  formatAuditHeadline,
  formatLatency,
  formatPlanDiffSummary,
  shortHash,
  toolCallStatusBadges,
} from "../lib/trace-format.ts";
import { resolveSelectedNodeId } from "../lib/workspace-state.ts";

function makeNode(id, state = "completed") {
  return {
    id,
    kind: id === "supervisor" ? "supervisor" : id === "critic" ? "critic" : "research",
    title: id,
    subtitle: "Researcher",
    state,
    worker: "Researcher",
    attempt: 1,
    maxAttempts: 2,
    durationMs: 120,
    summary: "",
    input: {},
    output: null,
    sources: [],
    position: { x: 0, y: 0 },
  };
}

test("resolveSelectedNodeId honors ?node= deep links, manual picks, and safe fallbacks", () => {
  const nodes = [
    makeNode("supervisor", "completed"),
    makeNode("research-1", "running"),
    makeNode("research-2", "completed"),
    makeNode("critic", "waiting_approval"),
  ];

  // Without ?node= or manual pick, prefers running node.
  assert.equal(resolveSelectedNodeId(nodes, null, "run-1", null), "research-1");

  // Deep-link ?node=research-2 overrides preferredNode.
  assert.equal(resolveSelectedNodeId(nodes, null, "run-1", "research-2"), "research-2");

  // Explicit user click overrides ?node=.
  assert.equal(
    resolveSelectedNodeId(nodes, { runId: "run-1", id: "critic" }, "run-1", "research-2"),
    "critic",
  );

  // Pick from a different run is ignored and ?node= applies.
  assert.equal(
    resolveSelectedNodeId(nodes, { runId: "run-old", id: "critic" }, "run-1", "research-2"),
    "research-2",
  );

  // Unknown ?node= safely falls back to preferredNode.
  assert.equal(resolveSelectedNodeId(nodes, null, "run-1", "nonexistent"), "research-1");
});

test("trace formatting helpers render tool badges, latency, short hashes, and audit summaries", () => {
  assert.equal(shortHash("abcdef1234567890abcdef"), "abcdef123456");
  assert.equal(shortHash(null), "—");
  assert.equal(formatLatency(42), "42ms");
  assert.equal(formatLatency(1500), "1.50s");
  assert.equal(formatLatency(null), "—");

  const okWithRetryAndCache = {
    id: "tc-1",
    taskId: "research-1",
    attempt: 1,
    toolName: "web_search",
    status: "ok",
    rawStatus: "committed",
    query: "postgres wal",
    url: null,
    expression: null,
    target: "postgres wal",
    latencyMs: 35,
    retryCount: 1,
    cacheHits: 2,
    policyBlocked: false,
    errorClass: null,
    errorMessage: null,
    createdAt: "2026-12-19T10:00:00Z",
    committedAt: "2026-12-19T10:00:01Z",
  };
  assert.deepEqual(
    toolCallStatusBadges(okWithRetryAndCache).map((b) => b.label),
    ["ok", "retry", "cache hit ×2"],
  );

  const policyBlockedCall = {
    ...okWithRetryAndCache,
    id: "tc-2",
    toolName: "fetch_page",
    status: "blocked",
    policyBlocked: true,
    retryCount: 0,
    cacheHits: 0,
    errorClass: "permanent",
    errorMessage: "Domain 'blocked.example' is blocked by run policy.",
  };
  assert.deepEqual(toolCallStatusBadges(policyBlockedCall), [
    { label: "policy blocked", tone: "error" },
  ]);

  const diff = {
    added: ["research-4"],
    removed: ["research-3"],
    modified: [{ taskId: "research-1", before: {}, after: {} }],
  };
  assert.equal(formatPlanDiffSummary(diff), "+1 added · -1 removed · 1 edited");

  const planEntry = {
    id: "app-1",
    gate: "plan",
    status: "approved",
    note: "Focus on durability.",
    createdAt: "2026-12-19T10:00:00Z",
    resolvedAt: "2026-12-19T10:00:10Z",
    snapshotHash: "a".repeat(64),
    preDecisionSnapshotHash: "b".repeat(64),
    effectiveSnapshotHash: "a".repeat(64),
    planDiff: diff,
    allowedDomains: ["postgresql.org"],
    blockedDomains: ["medium.com"],
    excludedSourceIds: [],
    excludedEvidenceIds: [],
    targetTaskIds: [],
    createdTaskIds: [],
  };
  assert.equal(formatAuditHeadline(planEntry), "Plan approved");
  assert.deepEqual(formatAuditDetails(planEntry), [
    "Plan edits: +1 added · -1 removed · 1 edited",
    "Allowed domains: postgresql.org",
    "Blocked domains: medium.com",
    "Note: Focus on durability.",
  ]);

  const evidenceEntry = {
    ...planEntry,
    id: "app-2",
    gate: "evidence",
    status: "approved",
    planDiff: null,
    allowedDomains: null,
    blockedDomains: null,
    excludedSourceIds: ["src-1"],
    excludedEvidenceIds: ["ev-1"],
    note: "Highlight crash boundaries.",
  };
  assert.equal(formatAuditHeadline(evidenceEntry), "Evidence approved for synthesis");
  assert.deepEqual(formatAuditDetails(evidenceEntry), [
    "Excluded 1 source",
    "Note: Highlight crash boundaries.",
  ]);
});
