import assert from "node:assert/strict";
import test from "node:test";

import {
  MAX_REVISION_TARGETS,
  buildApprovePayload,
  buildRevisePayload,
  computeEvidenceSelection,
  toggleIdInSet,
  toggleTargetTaskId,
} from "../lib/approval-selection.ts";
import { mergeListedRuns } from "../lib/workspace-state.ts";

function makeMultiSourceCollected() {
  return {
    findings: [
      {
        taskId: "research-1",
        title: "WAL durability",
        question: "How does WAL preserve committed rows?",
        status: "completed",
        summary: "WAL records flush before commit.",
      },
      {
        taskId: "research-2",
        title: "Checkpoint recovery",
        question: "How do checkpoints bound replay?",
        status: "completed",
        summary: "Replay starts from the latest checkpoint.",
      },
      {
        taskId: "research-3",
        title: "Replication lag",
        question: "How does streaming replication apply WAL?",
        status: "completed",
        summary: "Standbys stream WAL segments.",
      },
      {
        taskId: "research-4",
        title: "Archival retention",
        question: "How does WAL archiving support PITR?",
        status: "completed",
        summary: "Archive segments enable PITR.",
      },
    ],
    sources: [
      {
        id: "src-1",
        title: "Postgres WAL Internals",
        domain: "postgresql.org",
        url: "https://postgresql.org/docs/wal",
        publisher: "PostgreSQL",
        retrievedAt: "2026-12-19T10:00:00Z",
        excerpt: "WAL guarantees durability.",
        fetchStatus: "ok",
      },
      {
        id: "src-2",
        title: "Checkpoint Tuning",
        domain: "example.org",
        url: "https://example.org/checkpoints",
        publisher: "Example",
        retrievedAt: "2026-12-19T10:01:00Z",
        excerpt: "Checkpoints bound recovery time.",
        fetchStatus: "ok",
      },
    ],
    evidence: [
      {
        id: "ev-1",
        taskId: "research-1",
        sourceId: "src-1",
        claim: "WAL flushes before commit.",
        passage: "WAL guarantees durability.",
        evidenceType: "quote",
        supportStatus: "supported",
        title: "Postgres WAL Internals",
        url: "https://postgresql.org/docs/wal",
        domain: "postgresql.org",
        publisher: "PostgreSQL",
        excerpt: "WAL guarantees durability.",
      },
      {
        id: "ev-2",
        taskId: "research-1",
        sourceId: "src-1",
        claim: "Redo runs sequentially.",
        passage: "Records replay in LSN order.",
        evidenceType: "quote",
        supportStatus: "supported",
        title: "Postgres WAL Internals",
        url: "https://postgresql.org/docs/wal",
        domain: "postgresql.org",
        publisher: "PostgreSQL",
        excerpt: "WAL guarantees durability.",
      },
      {
        id: "ev-3",
        taskId: "research-2",
        sourceId: "src-2",
        claim: "Checkpoints bound replay.",
        passage: "Checkpoints bound recovery time.",
        evidenceType: "quote",
        supportStatus: "supported",
        title: "Checkpoint Tuning",
        url: "https://example.org/checkpoints",
        domain: "example.org",
        publisher: "Example",
        excerpt: "Checkpoints bound recovery time.",
      },
    ],
    critic: {
      summary: "Citation check finished. No unresolved issues.",
      issues: [],
      failedTasks: [],
      revisionsIgnored: [],
      judgments: [],
      gaps: [],
    },
  };
}

test("computeEvidenceSelection cascades source exclusions to passages and enforces non-empty subset", () => {
  const collected = makeMultiSourceCollected();

  const initial = computeEvidenceSelection(collected, new Set(), new Set());
  assert.equal(initial.includedSources, 2);
  assert.equal(initial.includedEvidence, 3);
  assert.equal(initial.canApprove, true);
  assert.equal(initial.summaryLabel, "Synthesizing with 2 of 2 sources · 3 of 3 passages");

  // Excluding src-1 cascades to ev-1 and ev-2, leaving src-2 and ev-3.
  const excludedSrc1 = toggleIdInSet(new Set(), "src-1");
  const afterSrc1 = computeEvidenceSelection(collected, excludedSrc1, new Set());
  assert.equal(afterSrc1.includedSources, 1);
  assert.equal(afterSrc1.includedEvidence, 1);
  assert.equal(afterSrc1.canApprove, true);
  assert.deepEqual(afterSrc1.excludedSourceIds, ["src-1"]);
  assert.deepEqual(Array.from(afterSrc1.cascadedEvidenceIds).sort(), ["ev-1", "ev-2"]);
  assert.equal(afterSrc1.summaryLabel, "Synthesizing with 1 of 2 sources · 1 of 3 passages");

  // Also excluding ev-3 leaves 1 source but 0 passages -> Approve must be disabled.
  const excludedEv3 = toggleIdInSet(new Set(), "ev-3");
  const zeroPassages = computeEvidenceSelection(collected, excludedSrc1, excludedEv3);
  assert.equal(zeroPassages.includedSources, 1);
  assert.equal(zeroPassages.includedEvidence, 0);
  assert.equal(zeroPassages.canApprove, false);

  // Excluding all sources disables Approve.
  const allSourcesExcluded = toggleIdInSet(excludedSrc1, "src-2");
  const zeroSources = computeEvidenceSelection(collected, allSourcesExcluded, new Set());
  assert.equal(zeroSources.includedSources, 0);
  assert.equal(zeroSources.includedEvidence, 0);
  assert.equal(zeroSources.canApprove, false);

  // Re-including src-1 restores ev-1 and ev-2 while keeping individual ev-3 exclusion.
  const restoredSrc1 = toggleIdInSet(excludedSrc1, "src-1");
  const afterRestore = computeEvidenceSelection(collected, restoredSrc1, excludedEv3);
  assert.equal(afterRestore.includedSources, 2);
  assert.equal(afterRestore.includedEvidence, 2);
  assert.equal(afterRestore.canApprove, true);
  assert.deepEqual(Array.from(afterRestore.effectiveExcludedEvidenceIds), ["ev-3"]);
});

test("buildApprovePayload and buildRevisePayload remain backwards-compatible and include optional controls", () => {
  assert.deepEqual(buildApprovePayload({ note: "" }), { note: "" });
  assert.deepEqual(
    buildApprovePayload({
      note: "Focus on crash recovery",
      snapshotHash: "a".repeat(64),
      excludedSourceIds: ["src-1"],
      excludedEvidenceIds: ["ev-1", "ev-2"],
    }),
    {
      note: "Focus on crash recovery",
      snapshotHash: "a".repeat(64),
      excludedSourceIds: ["src-1"],
      excludedEvidenceIds: ["ev-1", "ev-2"],
    },
  );
  // Empty arrays are omitted cleanly.
  assert.deepEqual(
    buildApprovePayload({
      note: "ok",
      snapshotHash: "b".repeat(64),
      excludedSourceIds: [],
      excludedEvidenceIds: [],
    }),
    {
      note: "ok",
      snapshotHash: "b".repeat(64),
    },
  );

  assert.deepEqual(buildRevisePayload({ note: "Dig deeper" }), { note: "Dig deeper" });
  assert.deepEqual(
    buildRevisePayload({
      note: "Check primary docs",
      snapshotHash: "c".repeat(64),
      targetTaskIds: ["research-2", "research-3"],
    }),
    {
      note: "Check primary docs",
      snapshotHash: "c".repeat(64),
      targetTaskIds: ["research-2", "research-3"],
    },
  );
});

test("toggleTargetTaskId caps selections at MAX_REVISION_TARGETS and toggles cleanly", () => {
  let selected = [];
  selected = toggleTargetTaskId(selected, "research-1");
  selected = toggleTargetTaskId(selected, "research-2");
  selected = toggleTargetTaskId(selected, "research-3");
  assert.equal(selected.length, MAX_REVISION_TARGETS);

  // Fourth selection is ignored until one is unchecked.
  const capped = toggleTargetTaskId(selected, "research-4");
  assert.deepEqual(capped, ["research-1", "research-2", "research-3"]);

  // Unchecking allows selecting another task.
  const removed = toggleTargetTaskId(capped, "research-2");
  assert.deepEqual(removed, ["research-1", "research-3"]);
  const swapped = toggleTargetTaskId(removed, "research-4");
  assert.deepEqual(swapped, ["research-1", "research-3", "research-4"]);
});

test("mergeListedRuns preserves granular approval metadata on same-stage hydration", () => {
  const collected = makeMultiSourceCollected();
  const detailed = {
    id: "run-granular-1",
    question: "How does WAL replay work?",
    status: "running",
    backendStatus: "SYNTHESIZING",
    phase: "Synthesizing",
    sourceCount: 2,
    startedAt: "2026-12-19T10:00:00Z",
    updatedAt: "2026-12-19T10:02:00Z",
    completedAt: null,
    durationMs: null,
    config: { depth: "survey", sources: "primary", budget: "standard" },
    hasReport: false,
    approval: {
      gate: "evidence",
      status: "approved",
      note: "Keep summary concise",
      unresolved: [],
      outline: [{ id: "summary", label: "Executive summary" }],
      snapshotHash: "d".repeat(64),
      excludedSourceIds: ["src-2"],
      excludedEvidenceIds: ["ev-3"],
      collected,
    },
    collected,
  };

  const summary = { ...detailed };
  delete summary.approval;
  delete summary.collected;

  const merged = mergeListedRuns([detailed], [summary]);
  assert.equal(merged.length, 1);
  assert.deepEqual(merged[0].approval?.excludedSourceIds, ["src-2"]);
  assert.deepEqual(merged[0].approval?.excludedEvidenceIds, ["ev-3"]);
  assert.equal(merged[0].approval?.snapshotHash, "d".repeat(64));
});
