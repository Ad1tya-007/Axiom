import assert from "node:assert/strict";
import test from "node:test";

import { deriveLiveInvestigation } from "../lib/live-investigation.ts";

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
      attempt: 1,
      maxAttempts: 2,
      durationMs: 10,
      summary: "done",
      input: {},
      output: {},
      sources: [],
      position: { x: 0, y: 0 },
    },
    {
      id: "critic",
      kind: "critic",
      title: "Critic",
      subtitle: "",
      state: "waiting_approval",
      worker: "c",
      attempt: 1,
      maxAttempts: 1,
      durationMs: null,
      summary: "",
      input: {},
      output: null,
      sources: [],
      position: { x: 0, y: 0 },
    },
  ],
  edges: [],
};

const collected = {
  findings: [
    {
      taskId: "research-1",
      title: "WAL durability",
      question: "How does WAL work?",
      status: "completed",
      summary: "First attempt summary",
    },
    {
      taskId: "research-1",
      title: "WAL durability",
      question: "How does WAL work?",
      status: "completed",
      summary: "Retry summary",
    },
  ],
  sources: [],
  evidence: [],
  critic: null,
};

test("retried findings collapse to the latest task result", () => {
  const live = deriveLiveInvestigation({
    run: {
      id: "run-1",
      question: "WAL?",
      status: "running",
      sourceCount: 1,
      startedAt: null,
      updatedAt: "2026-12-19T09:00:00Z",
      completedAt: null,
      durationMs: null,
      phase: "Research",
      config: { depth: "standard", sources: "primary", budget: "standard" },
      hasReport: false,
      collected,
    },
    graph: {
      ...graph,
      nodes: graph.nodes.map((node) =>
        node.id === "research-1" ? { ...node, state: "running" } : { ...node, state: "queued" },
      ),
    },
  });
  assert.equal(live.findings.length, 1);
  assert.equal(live.findings[0].summary, "Retry summary");
  assert.equal(live.currentFinding, null);
  assert.equal(live.findings[0].stale, true);
});

test("an open evidence gate hides the live current finding", () => {
  const live = deriveLiveInvestigation({
    run: {
      id: "run-1",
      question: "WAL?",
      status: "awaiting_review",
      sourceCount: 1,
      startedAt: null,
      updatedAt: "2026-12-19T09:00:00Z",
      completedAt: null,
      durationMs: null,
      phase: "Awaiting approval",
      config: { depth: "standard", sources: "primary", budget: "standard" },
      hasReport: false,
      approval: {
        gate: "evidence",
        status: "pending",
        note: "",
        unresolved: [],
        outline: [],
        collected,
      },
    },
    graph,
  });
  assert.equal(live.gateOpen, true);
  assert.equal(live.currentFinding, null);
  assert.match(live.note, /evidence gate is open/);
  assert.equal(live.nextActionHref, "/runs/run-1/review");
});

test("a pinned task stays selected while the stream continues", () => {
  const live = deriveLiveInvestigation({
    run: {
      id: "run-1",
      question: "WAL?",
      status: "running",
      sourceCount: 1,
      startedAt: null,
      updatedAt: "2026-12-19T09:00:00Z",
      completedAt: null,
      durationMs: null,
      phase: "Research",
      config: { depth: "standard", sources: "primary", budget: "standard" },
      hasReport: false,
      collected,
    },
    graph,
    pinnedTaskId: "research-1",
  });
  assert.equal(live.currentTaskId, "research-1");
  assert.equal(live.currentTaskTitle, "WAL durability");
});
