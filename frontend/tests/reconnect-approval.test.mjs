import assert from "node:assert/strict";
import test from "node:test";

import { openRunEventStream } from "../lib/sse-stream.ts";
import {
  applyActivityToGraph,
  isStaleRunUpdate,
  lastActivitySequence,
  mergeActivityEvents,
  mergeListedRuns,
  upsertRun,
} from "../lib/workspace-state.ts";

function makeCollected() {
  return {
    findings: [
      {
        taskId: "research-1",
        title: "WAL durability",
        question: "How does WAL replay preserve committed rows?",
        status: "completed",
        summary: "Stored passages from fetched pages.",
      },
    ],
    sources: [
      {
        id: "src-1",
        title: "Postgres WAL Replay",
        domain: "example.org",
        url: "https://example.org/docs/wal",
        publisher: "example.org",
        retrievedAt: "2026-12-14T10:00:00Z",
        excerpt: "Committed WAL records survive crash recovery.",
        fetchStatus: "ok",
      },
    ],
    evidence: [
      {
        id: "ev-1",
        taskId: "research-1",
        sourceId: "src-1",
        claim: "Committed WAL records survive crash recovery.",
        passage: "Committed WAL records survive crash recovery.",
        evidenceType: "quote",
        supportStatus: "supported",
        semanticSupport: "supports",
        title: "Postgres WAL Replay",
        url: "https://example.org/docs/wal",
        domain: "example.org",
        publisher: "example.org",
        excerpt: "Committed WAL records survive crash recovery.",
      },
    ],
    critic: {
      summary: "Citation check finished. No unresolved issues.",
      issues: [],
      failedTasks: [],
      revisionsIgnored: [],
      judgments: [{ evidenceId: "ev-1", supportStatus: "supported", semanticSupport: "supports" }],
      gaps: [],
    },
  };
}

function makeDetailedWaitingRun(overrides = {}) {
  const collected = makeCollected();
  return {
    id: "run-approval-1",
    question: "How does WAL replay preserve committed state across worker restarts?",
    status: "awaiting_review",
    backendStatus: "WAITING_APPROVAL",
    phase: "Awaiting approval",
    sourceCount: 1,
    startedAt: "2026-12-14T10:00:00Z",
    updatedAt: "2026-12-14T10:01:00Z",
    completedAt: null,
    durationMs: null,
    config: { depth: "survey", sources: "primary", budget: "standard" },
    hasReport: false,
    approval: {
      status: "pending",
      note: "",
      unresolved: [],
      outline: [{ id: "summary", label: "Executive summary" }],
      snapshotHash: "a".repeat(64),
      collected,
    },
    collected,
    ...overrides,
  };
}

test("fresh-tab listRuns hydration preserves approval decision, snapshotHash, and collected evidence", () => {
  const detailed = makeDetailedWaitingRun();
  const listedSummary = {
    ...detailed,
    approval: undefined,
    collected: undefined,
  };
  delete listedSummary.approval;
  delete listedSummary.collected;

  // Scenario A: run is inside the top-50 list returned by GET /api/runs.
  const merged = mergeListedRuns([detailed], [listedSummary]);
  assert.equal(merged.length, 1);
  assert.deepEqual(merged[0].approval, detailed.approval);
  assert.equal(merged[0].approval?.snapshotHash, detailed.approval.snapshotHash);
  assert.deepEqual(merged[0].collected, detailed.collected);

  // Scenario B: run is older than the newest 50 runs so GET /api/runs omits it.
  const otherSummary = {
    ...listedSummary,
    id: "run-newer-99",
    updatedAt: "2026-12-14T11:00:00Z",
  };
  const mergedOlder = mergeListedRuns([detailed], [otherSummary]);
  assert.equal(mergedOlder.length, 2);
  const kept = mergedOlder.find((item) => item.id === detailed.id);
  assert.deepEqual(kept, detailed);
  assert.equal(kept?.approval?.snapshotHash, detailed.approval.snapshotHash);

  // Scenario C: stale listRuns snapshot does not overwrite a newer detail fetch.
  const staleSummary = {
    ...listedSummary,
    status: "running",
    backendStatus: "RUNNING",
    phase: "Research",
    updatedAt: "2026-12-14T10:00:30Z",
  };
  const mergedAgainstStale = mergeListedRuns([detailed], [staleSummary]);
  assert.equal(mergedAgainstStale[0].status, "awaiting_review");
  assert.deepEqual(mergedAgainstStale[0].approval, detailed.approval);
  assert.equal(mergedAgainstStale[0].approval?.snapshotHash, detailed.approval.snapshotHash);

  // Scenario D: newer stage transition clears stale pending approval.
  const newerCompleted = {
    ...listedSummary,
    status: "completed",
    backendStatus: "COMPLETED",
    phase: "Completed",
    hasReport: true,
    updatedAt: "2026-12-14T10:05:00Z",
  };
  const mergedCompleted = mergeListedRuns([detailed], [newerCompleted]);
  assert.equal(mergedCompleted[0].status, "completed");
  assert.equal(mergedCompleted[0].approval, undefined);

  // Scenario E: newer WAITING_APPROVAL summary after a revision cycle drops stale snapshotHash.
  const revisedWaiting = {
    ...listedSummary,
    sourceCount: 2,
    updatedAt: "2026-12-14T10:03:00Z",
  };
  const mergedRevised = mergeListedRuns([detailed], [revisedWaiting]);
  assert.equal(mergedRevised[0].status, "awaiting_review");
  assert.equal(mergedRevised[0].sourceCount, 2);
  assert.equal(mergedRevised[0].approval, undefined);
  assert.equal(mergedRevised[0].collected, undefined);
});

test("isStaleRunUpdate rejects older timestamps while allowing equal or newer updates", () => {
  const cached = makeDetailedWaitingRun({ updatedAt: "2026-12-14T10:01:00Z" });
  const older = makeDetailedWaitingRun({ updatedAt: "2026-12-14T10:00:30Z" });
  const equal = makeDetailedWaitingRun({ updatedAt: "2026-12-14T10:01:00Z" });
  const newer = makeDetailedWaitingRun({ updatedAt: "2026-12-14T10:02:00Z" });

  assert.equal(isStaleRunUpdate(undefined, older), false);
  assert.equal(isStaleRunUpdate(cached, older), true);
  assert.equal(isStaleRunUpdate(cached, equal), false);
  assert.equal(isStaleRunUpdate(cached, newer), false);
});

test("SSE replay on reopened tab keeps critic waiting_approval and deduplicates events in order", () => {
  const run = makeDetailedWaitingRun();
  let graph = {
    runId: run.id,
    nodes: [
      {
        id: "research-1",
        kind: "research",
        title: "WAL durability",
        subtitle: "Researcher",
        state: "completed",
        worker: "Researcher",
        attempt: 1,
        maxAttempts: 2,
        durationMs: 1200,
        summary: "Stored passages from fetched pages.",
        input: {},
        output: { summary: "Stored passages from fetched pages." },
        sources: [],
        position: { x: 300, y: 0 },
      },
      {
        id: "critic",
        kind: "critic",
        title: "Check the evidence",
        subtitle: "Check support",
        state: "waiting_approval",
        worker: "Evidence critic",
        attempt: 1,
        maxAttempts: 2,
        durationMs: 400,
        summary: "Citation check finished.",
        input: {},
        output: { summary: "Citation check finished." },
        sources: [],
        position: { x: 600, y: 0 },
      },
    ],
    edges: [],
  };

  const replayed = [
    {
      id: "3",
      at: "2026-12-14T10:00:10Z",
      severity: "error",
      message: "WAL durability hit a tool error.",
      taskId: "research-1",
      taskLabel: "WAL durability",
    },
    {
      id: "4",
      at: "2026-12-14T10:00:20Z",
      severity: "success",
      message: "WAL durability finished.",
      taskId: "research-1",
      taskLabel: "WAL durability",
    },
    {
      id: "5",
      at: "2026-12-14T10:00:30Z",
      severity: "success",
      message: "Check the evidence finished.",
      taskId: "critic",
      taskLabel: "Check the evidence",
    },
    {
      id: "6",
      at: "2026-12-14T10:00:31Z",
      severity: "warning",
      message: "Waiting for approval.",
    },
  ];

  let activity = [];
  for (const event of [replayed[2], replayed[0], replayed[1], replayed[2], replayed[3]]) {
    activity = mergeActivityEvents(activity, event);
    graph = applyActivityToGraph(graph, event, run);
  }

  assert.deepEqual(
    activity.map((event) => event.id),
    ["3", "4", "5", "6"],
  );
  assert.equal(lastActivitySequence(activity), 6);
  assert.equal(graph.nodes.find((node) => node.id === "research-1")?.state, "completed");
  assert.equal(graph.nodes.find((node) => node.id === "critic")?.state, "waiting_approval");
});

test("upsertRun updates existing run in place without reordering", () => {
  const first = makeDetailedWaitingRun({ id: "run-1" });
  const second = makeDetailedWaitingRun({ id: "run-2" });
  const updatedSecond = makeDetailedWaitingRun({ id: "run-2", phase: "Updated" });

  const list = upsertRun([first, second], updatedSecond);
  assert.deepEqual(
    list.map((item) => item.id),
    ["run-1", "run-2"],
  );
  assert.equal(list[1].phase, "Updated");
});

test("openRunEventStream replays on reopen, stops cleanly on tab close, and resumes after CLOSED error", async () => {
  const instances = [];

  class MockEventSource {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSED = 2;

    constructor(url) {
      this.url = url;
      this.readyState = MockEventSource.OPEN;
      this.listeners = new Map();
      this.onopen = null;
      this.onerror = null;
      this.closed = false;
      instances.push(this);
    }

    addEventListener(type, fn) {
      const list = this.listeners.get(type) ?? [];
      list.push(fn);
      this.listeners.set(type, list);
    }

    emit(type, payload) {
      for (const fn of this.listeners.get(type) ?? []) fn(payload);
    }

    close() {
      this.closed = true;
      this.readyState = MockEventSource.CLOSED;
    }
  }

  // Tab 1 subscribes, receives events 1 and 2, then closes.
  const tab1Received = [];
  let tab1Disconnects = 0;
  const stopTab1 = openRunEventStream(
    (after) => `/api/runs/run-1/events${after ? `?after=${after}` : ""}`,
    {
      onEvent: (event) => tab1Received.push(event),
      onOpen: () => {},
      onDisconnect: () => {
        tab1Disconnects += 1;
      },
    },
    { EventSourceImpl: MockEventSource, reconnectDelayMs: 10 },
  );

  assert.equal(instances.length, 1);
  assert.equal(instances[0].url, "/api/runs/run-1/events");
  instances[0].emit("activity", {
    lastEventId: "1",
    data: JSON.stringify({ id: "1", at: "2026-12-14T10:00:00Z", severity: "info", message: "Planning started." }),
  });
  instances[0].emit("activity", {
    lastEventId: "2",
    data: JSON.stringify({ id: "2", at: "2026-12-14T10:00:01Z", severity: "warning", message: "Waiting for approval." }),
  });
  assert.deepEqual(
    tab1Received.map((e) => e.id),
    ["1", "2"],
  );

  // Close Tab 1: late events/errors must be ignored.
  stopTab1();
  assert.equal(instances[0].closed, true);
  instances[0].emit("activity", {
    lastEventId: "3",
    data: JSON.stringify({ id: "3", at: "2026-12-14T10:00:02Z", severity: "info", message: "Late frame." }),
  });
  instances[0].onerror?.();
  assert.equal(tab1Received.length, 2);
  assert.equal(tab1Disconnects, 0);

  // Tab 2 opens fresh: replays 1 & 2, ignores duplicate 2, then recovers from a CLOSED drop using ?after=2.
  const tab2Received = [];
  let tab2Disconnects = 0;
  const stopTab2 = openRunEventStream(
    (after) => `/api/runs/run-1/events${after ? `?after=${after}` : ""}`,
    {
      onEvent: (event) => tab2Received.push(event),
      onOpen: () => {},
      onDisconnect: () => {
        tab2Disconnects += 1;
      },
    },
    { EventSourceImpl: MockEventSource, reconnectDelayMs: 10 },
  );

  assert.equal(instances.length, 2);
  assert.equal(instances[1].url, "/api/runs/run-1/events");
  instances[1].emit("activity", {
    lastEventId: "1",
    data: JSON.stringify({ id: "1", at: "2026-12-14T10:00:00Z", severity: "info", message: "Planning started." }),
  });
  instances[1].emit("activity", {
    lastEventId: "2",
    data: JSON.stringify({ id: "2", at: "2026-12-14T10:00:01Z", severity: "warning", message: "Waiting for approval." }),
  });
  // Duplicate frame 2 must be dropped.
  instances[1].emit("activity", {
    lastEventId: "2",
    data: JSON.stringify({ id: "2", at: "2026-12-14T10:00:01Z", severity: "warning", message: "Waiting for approval." }),
  });
  assert.deepEqual(tab2Received, tab1Received);

  // Simulate browser closing EventSource permanently -> should auto-reconnect with ?after=2.
  instances[1].readyState = MockEventSource.CLOSED;
  instances[1].onerror?.();
  assert.equal(tab2Disconnects, 1);

  await new Promise((resolve) => setTimeout(resolve, 25));
  assert.equal(instances.length, 3);
  assert.equal(instances[2].url, "/api/runs/run-1/events?after=2");
  instances[2].emit("activity", {
    lastEventId: "3",
    data: JSON.stringify({ id: "3", at: "2026-12-14T10:00:05Z", severity: "success", message: "Synthesis was approved." }),
  });
  assert.deepEqual(
    tab2Received.map((e) => e.id),
    ["1", "2", "3"],
  );

  stopTab2();
});

test("WAITING_PLAN_APPROVAL hydration preserves planSnapshotHash and tasks across listRuns and SSE replay", () => {
  const planDetailed = {
    id: "run-plan-1",
    question: "How does Postgres replay WAL records?",
    status: "awaiting_review",
    backendStatus: "WAITING_PLAN_APPROVAL",
    phase: "Awaiting plan approval",
    sourceCount: 0,
    startedAt: "2026-12-19T10:00:00Z",
    updatedAt: "2026-12-19T10:00:05Z",
    completedAt: null,
    durationMs: null,
    config: {
      depth: "survey",
      sources: "primary",
      budget: "standard",
      requirePlanApproval: true,
      allowedDomains: ["postgresql.org"],
    },
    hasReport: false,
    metrics: {
      toolCalls: 0,
      toolCallCap: 30,
      iterations: 0,
      iterationCap: 6,
      retries: 0,
      promptTokens: null,
      completionTokens: null,
      costEstimate: null,
      costLabel: "unavailable",
    },
    approval: {
      gate: "plan",
      status: "pending",
      note: "",
      unresolved: [],
      outline: [{ id: "summary", label: "Executive summary" }],
      planSnapshotHash: "b".repeat(64),
      tasks: [
        {
          id: "research-1",
          title: "WAL durability",
          question: "How does WAL replay work?",
          taskType: "research",
          dependencies: [],
        },
      ],
      allowedDomains: ["postgresql.org"],
      blockedDomains: [],
      replanCount: 0,
      maxReplans: 2,
    },
  };

  const listedSummary = { ...planDetailed };
  delete listedSummary.approval;

  // Same-stage listRuns summary must not clobber pending plan approval details.
  const merged = mergeListedRuns([planDetailed], [listedSummary]);
  assert.equal(merged.length, 1);
  assert.equal(merged[0].approval?.gate, "plan");
  assert.equal(merged[0].approval?.planSnapshotHash, "b".repeat(64));
  assert.equal(merged[0].approval?.tasks?.length, 1);

  // Newer WAITING_PLAN_APPROVAL timestamp after a re-plan clears the stale snapshotHash.
  const replannedSummary = {
    ...listedSummary,
    updatedAt: "2026-12-19T10:01:00Z",
  };
  const mergedReplanned = mergeListedRuns([planDetailed], [replannedSummary]);
  assert.equal(mergedReplanned[0].approval, undefined);

  // SSE replay preserves supervisor waiting_approval state while awaiting plan review.
  let graph = {
    runId: planDetailed.id,
    nodes: [
      {
        id: "supervisor",
        kind: "supervisor",
        title: "Supervisor",
        subtitle: "Plan & coordinate",
        state: "waiting_approval",
        worker: "Supervisor",
        attempt: 1,
        maxAttempts: 2,
        durationMs: null,
        summary: "",
        input: {},
        output: { taskIds: ["research-1"] },
        sources: [],
        position: { x: 0, y: 0 },
      },
    ],
    edges: [],
  };

  graph = applyActivityToGraph(
    graph,
    {
      id: "2",
      at: "2026-12-19T10:00:05Z",
      severity: "warning",
      message: "Plan ready for approval.",
      taskId: "supervisor",
      taskLabel: "Supervisor",
    },
    planDetailed,
  );
  assert.equal(graph.nodes[0].state, "waiting_approval");
});

test("enriched PR 3 tool SSE messages preserve graph transitions and replay parity", () => {
  let graph = {
    runId: "run-trace-1",
    nodes: [
      {
        id: "research-1",
        kind: "research",
        title: "WAL durability",
        subtitle: "Researcher",
        state: "ready",
        worker: "Researcher",
        attempt: 1,
        maxAttempts: 2,
        durationMs: null,
        summary: "",
        input: {},
        output: null,
        sources: [],
        toolCalls: [],
        position: { x: 300, y: 0 },
      },
    ],
    edges: [],
  };

  // Enriched tool.completed keeps node running (does not prematurely mark completed).
  graph = applyActivityToGraph(graph, {
    id: "10",
    at: "2026-12-19T10:00:10Z",
    severity: "info",
    message: "WAL durability ran web_search (postgres wal replay) in 24ms.",
    taskId: "research-1",
    taskLabel: "WAL durability",
  });
  assert.equal(graph.nodes[0].state, "running");

  // Enriched tool.replayed keeps node running.
  graph = applyActivityToGraph(graph, {
    id: "11",
    at: "2026-12-19T10:00:11Z",
    severity: "info",
    message: "WAL durability reused cached fetch_page (https://example.org/docs/wal).",
    taskId: "research-1",
    taskLabel: "WAL durability",
  });
  assert.equal(graph.nodes[0].state, "running");

  // Enriched policy-blocked tool.failed still includes 'tool error' -> transitions to failed.
  graph = applyActivityToGraph(graph, {
    id: "12",
    at: "2026-12-19T10:00:12Z",
    severity: "error",
    message: "WAL durability hit a tool error: fetch_page https://blocked.example/x blocked by policy.",
    taskId: "research-1",
    taskLabel: "WAL durability",
  });
  assert.equal(graph.nodes[0].state, "failed");

  // Task completion finishes the node, and out-of-order replay of tool errors never downgrades it.
  graph = applyActivityToGraph(graph, {
    id: "13",
    at: "2026-12-19T10:00:13Z",
    severity: "success",
    message: "WAL durability finished.",
    taskId: "research-1",
    taskLabel: "WAL durability",
  });
  assert.equal(graph.nodes[0].state, "completed");

  graph = applyActivityToGraph(graph, {
    id: "12",
    at: "2026-12-19T10:00:12Z",
    severity: "error",
    message: "WAL durability hit a tool error: fetch_page https://blocked.example/x blocked by policy.",
    taskId: "research-1",
    taskLabel: "WAL durability",
  });
  assert.equal(graph.nodes[0].state, "completed");
});

