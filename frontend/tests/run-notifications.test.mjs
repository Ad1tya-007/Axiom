import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  RunStatusTracker,
  buildRunNotification,
  extractViewedRunExecutionId,
  extractViewedRunReportId,
  extractViewedRunReviewId,
  formatPromptSnippet,
  hasActiveRuns,
  hasNonTerminalRuns,
  resolveEffectiveRunStatus,
  shouldSuppressRunNotification,
} from "../lib/run-notifications.ts";
import { MAX_VISIBLE_TOASTS, createToastStore } from "../lib/toast-store.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

function makeRun(overrides = {}) {
  return {
    id: "run-1",
    question: "How does PostgreSQL WAL replay guarantee crash durability across worker restarts?",
    status: "running",
    backendStatus: "RUNNING",
    phase: "Research",
    sourceCount: 3,
    startedAt: "2026-12-20T09:00:00Z",
    updatedAt: "2026-12-20T09:01:00Z",
    completedAt: null,
    durationMs: null,
    config: { depth: "standard", sources: "mixed", budget: "standard" },
    hasReport: false,
    ...overrides,
  };
}

test("initial hydration seeds historical runs silently and emits zero toasts", () => {
  const tracker = new RunStatusTracker();
  const initialRuns = [
    makeRun({ id: "r-done", status: "completed", backendStatus: "COMPLETED", hasReport: true }),
    makeRun({ id: "r-fail", status: "failed", backendStatus: "FAILED", errorSummary: "Provider timeout" }),
    makeRun({ id: "r-plan", status: "awaiting_review", backendStatus: "WAITING_PLAN_APPROVAL", phase: "Awaiting plan approval" }),
    makeRun({ id: "r-ev", status: "awaiting_review", backendStatus: "WAITING_APPROVAL", phase: "Awaiting approval" }),
    makeRun({ id: "r-paused", status: "paused", backendStatus: "PAUSED" }),
    makeRun({ id: "r-cancel", status: "cancelled", backendStatus: "CANCELLED" }),
    makeRun({ id: "r-active", status: "running", backendStatus: "RUNNING" }),
  ];

  const first = tracker.observe(initialRuns, { pathname: "/research", ownerId: "user-1" });
  assert.equal(first.notifications.length, 0);
  assert.equal(first.resolvedRunIds.length, 0);
  assert.equal(tracker.isHydrated(), true);

  // Subsequent poll with unchanged statuses still emits zero toasts.
  const second = tracker.observe(initialRuns, { pathname: "/research", ownerId: "user-1" });
  assert.equal(second.notifications.length, 0);
});

test("status transitions emit accurate toast payloads, tones, persistence, and action links", () => {
  const tracker = new RunStatusTracker();
  tracker.seed(
    [
      makeRun({ id: "r-complete", status: "running", backendStatus: "SYNTHESIZING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-complete-no-report", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-fail", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-plan", status: "queued", backendStatus: "PLANNING", phase: "Planning", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-ev", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-paused", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-cancel", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "r-progress", status: "queued", backendStatus: "CREATED", phase: "Queued", updatedAt: "2026-12-20T09:00:00Z" }),
    ],
    "user-1",
  );

  // Intermediate progress transitions must NOT spam toasts.
  const mid = tracker.observe(
    [
      makeRun({ id: "r-progress", status: "queued", backendStatus: "PLANNING", phase: "Planning", updatedAt: "2026-12-20T09:00:05Z" }),
    ],
    { pathname: "/research", ownerId: "user-1" },
  );
  assert.equal(mid.notifications.length, 0);

  const mid2 = tracker.observe(
    [
      makeRun({ id: "r-progress", status: "running", backendStatus: "RUNNING", phase: "Research", updatedAt: "2026-12-20T09:00:10Z" }),
    ],
    { pathname: "/research", ownerId: "user-1" },
  );
  assert.equal(mid2.notifications.length, 0);

  const mid3 = tracker.observe(
    [
      makeRun({ id: "r-progress", status: "running", backendStatus: "SYNTHESIZING", phase: "Synthesizing", updatedAt: "2026-12-20T09:00:15Z" }),
    ],
    { pathname: "/research", ownerId: "user-1" },
  );
  assert.equal(mid3.notifications.length, 0);

  // Meaningful lifecycle transitions.
  const result = tracker.observe(
    [
      makeRun({
        id: "r-complete",
        question: "Compare Raft and Paxos consensus failure models",
        status: "completed",
        backendStatus: "COMPLETED",
        hasReport: true,
        updatedAt: "2026-12-20T09:02:00Z",
      }),
      makeRun({
        id: "r-complete-no-report",
        status: "completed",
        backendStatus: "COMPLETED",
        hasReport: false,
        updatedAt: "2026-12-20T09:02:00Z",
      }),
      makeRun({
        id: "r-fail",
        status: "failed",
        backendStatus: "FAILED",
        errorSummary: "Upstream search quota exceeded",
        updatedAt: "2026-12-20T09:02:00Z",
      }),
      makeRun({
        id: "r-plan",
        status: "awaiting_review",
        backendStatus: "WAITING_PLAN_APPROVAL",
        phase: "Awaiting plan approval",
        updatedAt: "2026-12-20T09:02:00Z",
      }),
      makeRun({
        id: "r-ev",
        status: "awaiting_review",
        backendStatus: "WAITING_APPROVAL",
        phase: "Awaiting approval",
        updatedAt: "2026-12-20T09:02:00Z",
      }),
      makeRun({
        id: "r-paused",
        status: "paused",
        backendStatus: "PAUSED",
        updatedAt: "2026-12-20T09:02:00Z",
      }),
      makeRun({
        id: "r-cancel",
        status: "cancelled",
        backendStatus: "CANCELLED",
        updatedAt: "2026-12-20T09:02:00Z",
      }),
    ],
    { pathname: "/research", ownerId: "user-1" },
  );

  assert.equal(result.notifications.length, 7);
  const byId = new Map(result.notifications.map((n) => [n.runId, n]));

  assert.deepEqual(
    {
      kind: byId.get("r-complete").kind,
      title: byId.get("r-complete").title,
      actionHref: byId.get("r-complete").actionHref,
      actionLabel: byId.get("r-complete").actionLabel,
      description: byId.get("r-complete").description,
    },
    {
      kind: "success",
      title: "Research completed",
      actionHref: "/runs/r-complete/report",
      actionLabel: "View report",
      description: "Compare Raft and Paxos consensus failure models",
    },
  );
  assert.equal(byId.get("r-complete").durationMs, 8000);

  assert.equal(byId.get("r-complete-no-report").actionHref, "/runs/r-complete-no-report");
  assert.equal(byId.get("r-complete-no-report").actionLabel, "View run");

  assert.equal(byId.get("r-fail").kind, "error");
  assert.equal(byId.get("r-fail").title, "Research run failed");
  assert.equal(byId.get("r-fail").actionHref, "/runs/r-fail");
  assert.equal(byId.get("r-fail").meta, "Upstream search quota exceeded");
  assert.equal(byId.get("r-fail").durationMs, null);

  assert.equal(byId.get("r-plan").kind, "warning");
  assert.equal(byId.get("r-plan").title, "Plan ready for approval");
  assert.equal(byId.get("r-plan").actionHref, "/runs/r-plan/review");
  assert.equal(byId.get("r-plan").actionLabel, "Review plan");
  assert.equal(byId.get("r-plan").durationMs, null);

  assert.equal(byId.get("r-ev").kind, "warning");
  assert.equal(byId.get("r-ev").title, "Evidence ready for approval");
  assert.equal(byId.get("r-ev").actionHref, "/runs/r-ev/review");
  assert.equal(byId.get("r-ev").actionLabel, "Review evidence");
  assert.equal(byId.get("r-ev").durationMs, null);

  assert.equal(byId.get("r-paused").kind, "info");
  assert.equal(byId.get("r-paused").title, "Research run paused");
  assert.equal(byId.get("r-paused").actionHref, "/runs/r-paused");

  assert.equal(byId.get("r-cancel").kind, "info");
  assert.equal(byId.get("r-cancel").title, "Research run cancelled");
  assert.equal(byId.get("r-cancel").actionHref, "/runs/r-cancel");
});

test("deduplication prevents duplicate toasts across SSE + polling and handles stale snapshots cleanly", () => {
  const tracker = new RunStatusTracker();
  tracker.seed(
    [makeRun({ id: "r-1", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" })],
    "user-1",
  );

  // First observation via SSE triggers notification.
  const sse = tracker.observe(
    [makeRun({ id: "r-1", status: "awaiting_review", backendStatus: "WAITING_APPROVAL", updatedAt: "2026-12-20T09:01:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(sse.notifications.length, 1);

  // Concurrent/subsequent listRuns poll with the same (runId, status) does NOT re-fire.
  const poll = tracker.observe(
    [makeRun({ id: "r-1", status: "awaiting_review", backendStatus: "WAITING_APPROVAL", updatedAt: "2026-12-20T09:01:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(poll.notifications.length, 0);

  // Stale out-of-order poll with older timestamp does not regress or re-fire.
  const stale = tracker.observe(
    [makeRun({ id: "r-1", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:30Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(stale.notifications.length, 0);

  const afterStale = tracker.observe(
    [makeRun({ id: "r-1", status: "awaiting_review", backendStatus: "WAITING_APPROVAL", updatedAt: "2026-12-20T09:01:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(afterStale.notifications.length, 0);

  // Leaving WAITING_APPROVAL reports resolvedRunIds so lingering approval toast can be dismissed.
  const revised = tracker.observe(
    [makeRun({ id: "r-1", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:02:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.deepEqual(revised.resolvedRunIds, ["r-1"]);
  assert.equal(revised.notifications.length, 0);

  // A genuinely new revision gate with a newer updatedAt notifies again.
  const secondGate = tracker.observe(
    [makeRun({ id: "r-1", status: "awaiting_review", backendStatus: "WAITING_APPROVAL", updatedAt: "2026-12-20T09:03:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(secondGate.notifications.length, 1);
  assert.equal(secondGate.notifications[0].title, "Evidence ready for approval");

  // Terminal COMPLETED never re-fires even if observed again.
  const done1 = tracker.observe(
    [makeRun({ id: "r-1", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:04:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(done1.notifications.length, 1);
  const done2 = tracker.observe(
    [makeRun({ id: "r-1", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:04:00Z" })],
    { pathname: "/runs", ownerId: "user-1" },
  );
  assert.equal(done2.notifications.length, 0);

  // User-initiated recordSilent prevents redundant pause/cancel toast on the next poll.
  tracker.seed(
    [makeRun({ id: "r-user-cancel", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:05:00Z" })],
    "user-1",
  );
  tracker.recordSilent(
    makeRun({ id: "r-user-cancel", status: "cancelled", backendStatus: "CANCELLED", updatedAt: "2026-12-20T09:05:10Z" }),
  );
  const afterSilent = tracker.observe(
    [makeRun({ id: "r-user-cancel", status: "cancelled", backendStatus: "CANCELLED", updatedAt: "2026-12-20T09:05:10Z" })],
    { pathname: "/evaluations", ownerId: "user-1" },
  );
  assert.equal(afterSilent.notifications.length, 0);
});

test("route suppression suppresses redundant toasts on /runs/[id] but notifies on other routes", () => {
  assert.equal(extractViewedRunExecutionId("/runs/abc-123"), "abc-123");
  assert.equal(extractViewedRunExecutionId("/runs/abc-123/"), "abc-123");
  assert.equal(extractViewedRunExecutionId("/runs/abc-123/report"), null);
  assert.equal(extractViewedRunExecutionId("/runs"), null);
  assert.equal(extractViewedRunExecutionId("/research"), null);
  assert.equal(extractViewedRunReportId("/runs/abc-123/report"), "abc-123");
  assert.equal(extractViewedRunReportId("/runs/abc-123"), null);
  assert.equal(extractViewedRunReviewId("/runs/abc-123/review"), "abc-123");
  assert.equal(extractViewedRunReviewId("/runs/abc-123/review/"), "abc-123");
  assert.equal(extractViewedRunReviewId("/runs/abc-123"), null);

  assert.equal(shouldSuppressRunNotification("run-1", "/runs/run-1"), true);
  assert.equal(shouldSuppressRunNotification("run-1", "/runs/run-1/"), true);
  assert.equal(shouldSuppressRunNotification("run-1", "/runs/run-1/review"), true);
  assert.equal(shouldSuppressRunNotification("run-1", "/runs/run-2"), false);
  assert.equal(shouldSuppressRunNotification("run-1", "/runs/run-1/report"), false);
  assert.equal(shouldSuppressRunNotification("run-1", "/research"), false);
  assert.equal(shouldSuppressRunNotification("run-1", "/runs"), false);
  assert.equal(shouldSuppressRunNotification("run-1", "/settings"), false);
  assert.equal(shouldSuppressRunNotification("run-1", "/evaluations"), false);

  const tracker = new RunStatusTracker();
  tracker.seed(
    [
      makeRun({ id: "run-1", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
      makeRun({ id: "run-2", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" }),
    ],
    "user-1",
  );

  // While viewing /runs/run-1: run-1 is suppressed, run-2 notifies!
  const onRun1 = tracker.observe(
    [
      makeRun({ id: "run-1", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:01:00Z" }),
      makeRun({ id: "run-2", status: "awaiting_review", backendStatus: "WAITING_APPROVAL", updatedAt: "2026-12-20T09:01:00Z" }),
    ],
    { pathname: "/runs/run-1", ownerId: "user-1" },
  );
  assert.deepEqual(onRun1.notifications.map((n) => n.runId), ["run-2"]);

  // Navigating away to /research afterwards does NOT belatedly re-fire run-1.
  const onResearch = tracker.observe(
    [
      makeRun({ id: "run-1", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:01:00Z" }),
    ],
    { pathname: "/research", ownerId: "user-1" },
  );
  assert.equal(onResearch.notifications.length, 0);

  // Viewing /runs/run-3/report STILL notifies when run-3 transitions to COMPLETED.
  tracker.seed(
    [makeRun({ id: "run-3", status: "running", backendStatus: "SYNTHESIZING", updatedAt: "2026-12-20T09:02:00Z" })],
    "user-1",
  );
  const onReport = tracker.observe(
    [makeRun({ id: "run-3", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:03:00Z" })],
    { pathname: "/runs/run-3/report", ownerId: "user-1" },
  );
  assert.equal(onReport.notifications.length, 1);
  assert.equal(onReport.notifications[0].runId, "run-3");
});

test("logout and user switch reset tracked state cleanly with zero cross-user leakage", () => {
  const tracker = new RunStatusTracker();
  tracker.seed(
    [makeRun({ id: "run-a", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:00:00Z" })],
    "user-a",
  );

  // Explicit logout resets tracker.
  tracker.reset(null);
  assert.equal(tracker.getOwnerId(), null);
  assert.equal(tracker.isHydrated(), false);

  // Next user signs in and hydrates their runs -> zero toasts, even if same run ID were terminal.
  const userBFirst = tracker.observe(
    [
      makeRun({ id: "run-a", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:05:00Z" }),
      makeRun({ id: "run-b", status: "failed", backendStatus: "FAILED", updatedAt: "2026-12-20T09:05:00Z" }),
      makeRun({ id: "run-b-live", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:05:00Z" }),
    ],
    { pathname: "/research", ownerId: "user-b" },
  );
  assert.equal(userBFirst.notifications.length, 0);
  assert.equal(tracker.getOwnerId(), "user-b");

  // Direct user switch (user-b -> user-c without intermediate reset) also seeds silently.
  const userCFirst = tracker.observe(
    [
      makeRun({ id: "run-b-live", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:06:00Z" }),
      makeRun({ id: "run-c-live", status: "running", backendStatus: "RUNNING", updatedAt: "2026-12-20T09:06:00Z" }),
    ],
    { pathname: "/research", ownerId: "user-c" },
  );
  assert.equal(userCFirst.notifications.length, 0);
  assert.equal(tracker.getOwnerId(), "user-c");

  // Subsequent transition for user-c notifies normally.
  const userCNext = tracker.observe(
    [
      makeRun({ id: "run-c-live", status: "completed", backendStatus: "COMPLETED", hasReport: true, updatedAt: "2026-12-20T09:07:00Z" }),
    ],
    { pathname: "/research", ownerId: "user-c" },
  );
  assert.equal(userCNext.notifications.length, 1);
  assert.equal(userCNext.notifications[0].runId, "run-c-live");
});

test("status resolution, polling predicates, and prompt snippet formatting handle fallback shapes", () => {
  assert.equal(
    resolveEffectiveRunStatus({
      status: "awaiting_review",
      backendStatus: undefined,
      phase: "Awaiting plan approval",
      approval: { gate: "plan", status: "pending", note: "", unresolved: [], outline: [] },
    }),
    "WAITING_PLAN_APPROVAL",
  );
  assert.equal(
    resolveEffectiveRunStatus({
      status: "awaiting_review",
      backendStatus: undefined,
      phase: "Awaiting approval",
      approval: { gate: "evidence", status: "pending", note: "", unresolved: [], outline: [] },
    }),
    "WAITING_APPROVAL",
  );

  assert.equal(hasActiveRuns([makeRun({ status: "completed", backendStatus: "COMPLETED" })]), false);
  assert.equal(hasActiveRuns([makeRun({ status: "awaiting_review", backendStatus: "WAITING_APPROVAL" })]), false);
  assert.equal(hasActiveRuns([makeRun({ status: "queued", backendStatus: "PLANNING" })]), true);
  assert.equal(hasActiveRuns([makeRun({ status: "running", backendStatus: "SYNTHESIZING" })]), true);

  assert.equal(hasNonTerminalRuns([makeRun({ status: "completed", backendStatus: "COMPLETED" })]), false);
  assert.equal(hasNonTerminalRuns([makeRun({ status: "cancelled", backendStatus: "CANCELLED" })]), false);
  assert.equal(hasNonTerminalRuns([makeRun({ status: "awaiting_review", backendStatus: "WAITING_APPROVAL" })]), true);
  assert.equal(hasNonTerminalRuns([makeRun({ status: "paused", backendStatus: "PAUSED" })]), true);

  assert.equal(formatPromptSnippet("   "), "Untitled research run");
  const longText = "Compare distributed storage durability guarantees across Postgres, FoundationDB, CockroachDB, TiKV, and Spanner under network partitions";
  const snippet = formatPromptSnippet(longText, 72);
  assert.ok(snippet.length <= 72);
  assert.ok(snippet.endsWith("…"));

  assert.equal(
    buildRunNotification(makeRun({ status: "running", backendStatus: "RUNNING" })),
    null,
  );
});

test("toast store enforces dedupe, run superseding, max visible stack, and clear on logout", () => {
  const store = createToastStore(MAX_VISIBLE_TOASTS);

  // Dedupe by dedupeKey.
  const id1 = store.push({ dedupeKey: "k1", kind: "success", title: "Research completed", runId: "r1", runStatus: "COMPLETED" });
  const id1Dup = store.push({ dedupeKey: "k1", kind: "success", title: "Research completed", runId: "r1", runStatus: "COMPLETED" });
  assert.equal(id1, id1Dup);
  assert.equal(store.getSnapshot().length, 1);

  // Supersede older lifecycle toast for same runId.
  store.push({ kind: "warning", title: "Evidence ready for approval", runId: "r2", runStatus: "WAITING_APPROVAL", durationMs: null });
  store.push({ kind: "success", title: "Research completed", runId: "r2", runStatus: "COMPLETED", durationMs: 8000 });
  assert.equal(store.getSnapshot().filter((t) => t.runId === "r2").length, 1);
  assert.equal(store.getSnapshot().find((t) => t.runId === "r2").runStatus, "COMPLETED");

  // Cap stack at MAX_VISIBLE_TOASTS, preferring to preserve persistent action-required toasts.
  store.clear();
  store.push({ title: "Persistent approval", kind: "warning", durationMs: null, runId: "p1", runStatus: "WAITING_APPROVAL" });
  store.push({ title: "Auto 1", kind: "success", durationMs: 5000 });
  store.push({ title: "Auto 2", kind: "info", durationMs: 5000 });
  store.push({ title: "Auto 3", kind: "success", durationMs: 5000 });
  store.push({ title: "Auto 4", kind: "success", durationMs: 5000 });
  assert.equal(store.getSnapshot().length, MAX_VISIBLE_TOASTS);
  assert.ok(
    store.getSnapshot().some((t) => t.title === "Persistent approval"),
    "Persistent approval toast should not be evicted ahead of auto-dismissing toasts",
  );
  assert.equal(
    store.getSnapshot().some((t) => t.title === "Auto 1"),
    false,
  );

  // dismissByRun with onlyStatuses filter.
  store.dismissByRun("p1", { onlyStatuses: ["COMPLETED"] });
  assert.equal(store.getSnapshot().some((t) => t.runId === "p1"), true);
  store.dismissByRun("p1", { onlyStatuses: ["WAITING_APPROVAL"] });
  assert.equal(store.getSnapshot().some((t) => t.runId === "p1"), false);

  // clear() wipes all visible toasts cleanly.
  store.clear();
  assert.equal(store.getSnapshot().length, 0);
});

test("app shell and layout wire ToastProvider, ToastViewport, and background run polling", () => {
  const layoutSource = fs.readFileSync(path.join(frontendRoot, "app/layout.tsx"), "utf8");
  assert.match(layoutSource, /ToastProvider/);

  const shellSource = fs.readFileSync(path.join(frontendRoot, "components/shell/AppShell.tsx"), "utf8");
  assert.match(shellSource, /ToastViewport/);

  const workspaceSource = fs.readFileSync(path.join(frontendRoot, "lib/workspace.tsx"), "utf8");
  assert.match(workspaceSource, /RunStatusTracker/);
  assert.match(workspaceSource, /visibilitychange/);
  assert.match(workspaceSource, /focus/);
  assert.match(workspaceSource, /toastStore\.clear\(\)/);
});
