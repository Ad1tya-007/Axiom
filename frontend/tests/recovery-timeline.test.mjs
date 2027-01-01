import assert from "node:assert/strict";
import test from "node:test";

import {
  buildRecoveryEvents,
  deriveRecoveryPlayback,
  replayGraphAt,
} from "../lib/recovery-timeline.ts";

const trace = {
  run: {
    id: "run-1",
    question: "WAL?",
    status: "failed",
    backendStatus: "FAILED",
    phase: "Failed",
    errorSummary: "timeout",
    config: {},
    caps: { toolCallCap: 12, iterationCap: 4 },
    metrics: { toolCalls: 4, toolCallCap: 12, iterations: 1, iterationCap: 4, retries: 1 },
    createdAt: "2026-12-19T09:00:00Z",
    startedAt: "2026-12-19T09:00:00Z",
    updatedAt: "2026-12-19T09:10:00Z",
    completedAt: "2026-12-19T09:10:00Z",
    durationMs: 600000,
    hasReport: false,
  },
  plan: {
    proposedTasks: [],
    executedTasks: [],
    diff: null,
    preDecisionPlanHash: null,
    effectivePlanHash: null,
    replanCount: 0,
    guardrails: { allowedDomains: [], blockedDomains: [] },
  },
  tasks: [
    {
      id: "research-1",
      taskType: "research",
      title: "WAL durability",
      question: "WAL?",
      dependencies: [],
      status: "completed",
      worker: "r",
      attempt: 2,
      maxAttempts: 2,
      createdAt: "2026-12-19T09:00:00Z",
      startedAt: "2026-12-19T09:01:00Z",
      completedAt: "2026-12-19T09:04:00Z",
      durationMs: 180000,
      summary: "done",
      toolCallCount: 2,
      sourceCount: 1,
      evidenceCount: 1,
    },
    {
      id: "research-2",
      taskType: "research",
      title: "Checkpoint recovery",
      question: "Checkpoints?",
      dependencies: [],
      status: "failed",
      worker: "r",
      attempt: 1,
      maxAttempts: 2,
      createdAt: "2026-12-19T09:00:00Z",
      startedAt: "2026-12-19T09:05:00Z",
      completedAt: "2026-12-19T09:08:00Z",
      durationMs: 180000,
      summary: "",
      error: { class: "transient", message: "timeout" },
      toolCallCount: 1,
      sourceCount: 0,
      evidenceCount: 0,
    },
  ],
  toolCalls: [
    {
      id: "call-1",
      taskId: "research-2",
      attempt: 1,
      toolName: "fetch_page",
      status: "blocked",
      rawStatus: "blocked",
      query: null,
      url: "https://example.org",
      expression: null,
      target: "https://example.org",
      latencyMs: 12,
      retryCount: 0,
      cacheHits: 0,
      policyBlocked: true,
      errorClass: "policy",
      errorMessage: "blocked",
      createdAt: "2026-12-19T09:06:00Z",
      committedAt: "2026-12-19T09:06:00Z",
    },
  ],
  sources: [],
  evidence: [],
  approvals: [
    {
      id: "appr-1",
      gate: "evidence",
      status: "pending",
      note: "",
      createdAt: "2026-12-19T09:04:30Z",
      resolvedAt: null,
      snapshotHash: null,
      preDecisionSnapshotHash: null,
      effectiveSnapshotHash: null,
      planDiff: null,
      allowedDomains: null,
      blockedDomains: null,
      excludedSourceIds: [],
      excludedEvidenceIds: [],
      targetTaskIds: [],
      createdTaskIds: [],
    },
  ],
  citations: [],
};

const graph = {
  runId: "run-1",
  nodes: [
    {
      id: "research-1",
      kind: "research",
      title: "WAL durability",
      subtitle: "",
      state: "completed",
      worker: "r",
      attempt: 2,
      maxAttempts: 2,
      durationMs: 180000,
      summary: "done",
      input: {},
      output: {},
      sources: [],
      position: { x: 0, y: 0 },
    },
    {
      id: "research-2",
      kind: "research",
      title: "Checkpoint recovery",
      subtitle: "",
      state: "failed",
      worker: "r",
      attempt: 1,
      maxAttempts: 2,
      durationMs: 180000,
      summary: "",
      input: {},
      output: null,
      sources: [],
      position: { x: 0, y: 0 },
    },
  ],
  edges: [],
};

test("timeline events come only from recorded task, tool, and approval times", () => {
  const events = buildRecoveryEvents(trace);
  assert.equal(events.some((event) => event.kind === "task_retry"), true);
  assert.equal(events.some((event) => event.kind === "tool_blocked"), true);
  assert.equal(events.some((event) => event.kind === "gate_opened"), true);
  assert.equal(events.every((event) => event.at), true);
});

test("playback does not invent a finished state before the recorded completion", () => {
  const replayed = replayGraphAt(graph, trace, "2026-12-19T09:02:00Z");
  assert.equal(replayed.nodes.find((node) => node.id === "research-1")?.state, "retry");
  assert.equal(replayed.nodes.find((node) => node.id === "research-2")?.state, "queued");
});

test("a live run does not look finished while the scrubber is open", () => {
  const playback = deriveRecoveryPlayback({
    run: {
      id: "run-1",
      question: "WAL?",
      status: "running",
      sourceCount: 1,
      startedAt: "2026-12-19T09:00:00Z",
      updatedAt: "2026-12-19T09:07:00Z",
      completedAt: null,
      durationMs: null,
      phase: "Research",
      config: { depth: "standard", sources: "primary", budget: "standard" },
      hasReport: false,
    },
    graph: {
      ...graph,
      nodes: graph.nodes.map((node) =>
        node.id === "research-2" ? { ...node, state: "running" } : node,
      ),
    },
    trace,
    index: 1,
  });
  assert.equal(playback.live, true);
  assert.match(playback.note, /still in progress/);
  assert.notEqual(
    playback.graph?.nodes.every((node) => node.state === "completed"),
    true,
  );
});
