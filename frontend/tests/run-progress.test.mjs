import assert from "node:assert/strict";
import test from "node:test";

import { resolveEffectiveRunStatus } from "../lib/run-notifications.ts";
import {
  deriveInvestigationProgress,
  inferInterruptedStage,
  remainingToolBudget,
} from "../lib/run-progress.ts";

function makeRun(overrides = {}) {
  return {
    id: "run-1",
    question: "How does PostgreSQL WAL replay guarantee crash durability?",
    status: "running",
    backendStatus: "RUNNING",
    phase: "Research",
    sourceCount: 3,
    startedAt: "2026-12-20T09:00:00Z",
    updatedAt: "2026-12-20T09:01:00Z",
    completedAt: null,
    durationMs: null,
    config: { depth: "standard", sources: "mixed", budget: "standard", requirePlanApproval: true },
    hasReport: false,
    metrics: { toolCalls: 8, toolCallCap: 30, iterations: 1, retries: 0, promptTokens: null, completionTokens: null, costEstimate: null, costLabel: "estimate" },
    ...overrides,
  };
}

function makeGraph(nodes) {
  return { runId: "run-1", nodes, edges: [] };
}

function node(partial) {
  return {
    id: partial.id,
    kind: partial.kind,
    title: partial.title,
    subtitle: "",
    state: partial.state,
    worker: "",
    attempt: 1,
    maxAttempts: 2,
    durationMs: null,
    summary: "",
    input: {},
    output: null,
    sources: [],
    position: { x: 0, y: 0 },
    ...partial,
  };
}

test("planning marks Plan current and asks for no human action", () => {
  const progress = deriveInvestigationProgress(
    makeRun({ status: "queued", backendStatus: "PLANNING", phase: "Planning" }),
  );
  assert.equal(progress.currentStageId, "plan");
  assert.equal(progress.stages[0].state, "current");
  assert.equal(progress.stages[1].state, "waiting");
  assert.equal(progress.nextAction, null);
  assert.equal(progress.remainingToolBudget, 22);
});

test("plan approval gate marks Approve plan current", () => {
  const progress = deriveInvestigationProgress(
    makeRun({
      status: "awaiting_review",
      backendStatus: "WAITING_PLAN_APPROVAL",
      phase: "Awaiting plan approval",
      approval: { gate: "plan", status: "pending" },
    }),
  );
  assert.equal(progress.currentStageId, "approve_plan");
  assert.equal(progress.stages[0].state, "complete");
  assert.equal(progress.stages[1].state, "current");
  assert.deepEqual(progress.nextAction, {
    kind: "approve_plan",
    label: "Approve plan",
    href: "/runs/run-1/review",
  });
});

test("research uses the running graph task and remaining tool budget", () => {
  const progress = deriveInvestigationProgress(
    makeRun(),
    makeGraph([
      node({ id: "supervisor", kind: "supervisor", title: "Supervisor", state: "completed" }),
      node({ id: "task-1", kind: "research", title: "WAL redo path", state: "running" }),
    ]),
  );
  assert.equal(progress.currentStageId, "research");
  assert.equal(progress.stages[1].state, "complete");
  assert.equal(progress.stages[2].state, "current");
  assert.equal(progress.activeTaskTitle, "WAL redo path");
  assert.equal(progress.nextAction, null);
});

test("skipped plan approval completes that step once research starts", () => {
  const progress = deriveInvestigationProgress(
    makeRun({
      config: { depth: "standard", sources: "mixed", budget: "tight", requirePlanApproval: false },
      metrics: { toolCalls: 2, toolCallCap: 12, iterations: 1, retries: 0, promptTokens: null, completionTokens: null, costEstimate: null, costLabel: "estimate" },
    }),
  );
  assert.equal(progress.stages[1].state, "complete");
  assert.equal(progress.remainingToolBudget, 10);
});

test("evidence gate asks the user to review evidence", () => {
  const progress = deriveInvestigationProgress(
    makeRun({
      status: "awaiting_review",
      backendStatus: "WAITING_APPROVAL",
      phase: "Awaiting approval",
      approval: { gate: "evidence", status: "pending" },
    }),
    makeGraph([
      node({ id: "critic", kind: "critic", title: "Evidence critic", state: "waiting_approval" }),
    ]),
  );
  assert.equal(progress.currentStageId, "evidence_gate");
  assert.equal(progress.stages[3].state, "current");
  assert.equal(progress.activeTaskTitle, "Evidence critic");
  assert.deepEqual(progress.nextAction, {
    kind: "review_evidence",
    label: "Review evidence",
    href: "/runs/run-1/review",
  });
});

test("synthesizing and completed runs expose report actions", () => {
  const synthesizing = deriveInvestigationProgress(
    makeRun({ status: "running", backendStatus: "SYNTHESIZING", phase: "Synthesizing" }),
  );
  assert.equal(synthesizing.currentStageId, "synthesize");
  assert.equal(synthesizing.stages[4].state, "current");
  assert.equal(synthesizing.nextAction, null);

  const completed = deriveInvestigationProgress(
    makeRun({
      status: "completed",
      backendStatus: "COMPLETED",
      phase: "Completed",
      hasReport: true,
    }),
  );
  assert.equal(completed.stages.every((stage) => stage.state === "complete"), true);
  assert.deepEqual(completed.nextAction, {
    kind: "open_report",
    label: "Open report",
    href: "/runs/run-1/report",
  });
});

test("paused and failed runs keep the interrupted stage", () => {
  const paused = deriveInvestigationProgress(
    makeRun({ status: "paused", backendStatus: "PAUSED", phase: "Paused" }),
    makeGraph([
      node({ id: "task-1", kind: "research", title: "Vendor notes", state: "running" }),
    ]),
  );
  assert.equal(paused.currentStageId, "research");
  assert.equal(paused.stages[2].state, "paused");
  assert.deepEqual(paused.nextAction, { kind: "resume", label: "Resume" });

  const failed = deriveInvestigationProgress(
    makeRun({ status: "failed", backendStatus: "FAILED", phase: "Failed" }),
    makeGraph([
      node({ id: "task-2", kind: "research", title: "Fetch timeout", state: "failed" }),
    ]),
  );
  assert.equal(inferInterruptedStage(makeRun({ status: "failed", backendStatus: "FAILED", phase: "Failed" }), makeGraph([
    node({ id: "task-2", kind: "research", title: "Fetch timeout", state: "failed" }),
  ])), "research");
  assert.equal(failed.stages[2].state, "failed");
  assert.equal(failed.activeTaskTitle, "Fetch timeout");
});

test("progress mapping follows the same effective status as notifications", () => {
  const samples = [
    makeRun({ status: "queued", backendStatus: "PLANNING", phase: "Planning" }),
    makeRun({ status: "awaiting_review", backendStatus: "WAITING_PLAN_APPROVAL", phase: "Awaiting plan approval" }),
    makeRun({ status: "running", backendStatus: "RUNNING", phase: "Research" }),
    makeRun({ status: "awaiting_review", backendStatus: "WAITING_APPROVAL", phase: "Awaiting approval" }),
    makeRun({ status: "running", backendStatus: "SYNTHESIZING", phase: "Synthesizing" }),
    makeRun({ status: "completed", backendStatus: "COMPLETED", phase: "Completed", hasReport: true }),
    makeRun({ status: "paused", backendStatus: undefined, phase: "Paused" }),
  ];
  const expectedStage = {
    PLANNING: "plan",
    WAITING_PLAN_APPROVAL: "approve_plan",
    RUNNING: "research",
    WAITING_APPROVAL: "evidence_gate",
    SYNTHESIZING: "synthesize",
    COMPLETED: "synthesize",
    PAUSED: "research",
  };
  for (const run of samples) {
    const status = resolveEffectiveRunStatus(run);
    const progress = deriveInvestigationProgress(run);
    assert.equal(progress.currentStageId, expectedStage[status]);
  }
});

test("remaining budget falls back to the configured call cap", () => {
  const budget = remainingToolBudget(
    makeRun({
      metrics: undefined,
      config: { depth: "survey", sources: "primary", budget: "extended" },
    }),
  );
  assert.deepEqual(budget, { remaining: 60, used: 0, cap: 60 });
});
