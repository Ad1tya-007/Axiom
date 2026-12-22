import assert from "node:assert/strict";
import test from "node:test";

import {
  collectTriageCounts,
  computeEvidenceSelection,
  excludeEvidenceIds,
  formatTriageCountLabel,
  includeAllEvidence,
  isInjectionOrUnclearPassage,
  isSnippetOnlyPassage,
  matchingEvidenceIds,
  passageMatchesTriageFilter,
  sourceMatchesTriageFilter,
} from "../lib/approval-selection.ts";

function makeTriageCollected() {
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
        title: "Blocked blog",
        domain: "blog.example",
        url: "https://blog.example/wal",
        publisher: "Example",
        retrievedAt: "2026-12-19T10:01:00Z",
        excerpt: "Snippet only excerpt.",
        fetchStatus: "blocked",
        injectionFlagged: true,
        injectionSeverity: "severe",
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
        semanticSupport: "supports",
        title: "Postgres WAL Internals",
        url: "https://postgresql.org/docs/wal",
        domain: "postgresql.org",
        publisher: "PostgreSQL",
        excerpt: "WAL guarantees durability.",
      },
      {
        id: "ev-2",
        taskId: "research-1",
        sourceId: "src-2",
        claim: "Blocked fetch still stored a snippet.",
        passage: "Snippet only excerpt.",
        evidenceType: "quote",
        supportStatus: "snippet_only",
        semanticSupport: "unclear",
        injectionFlagged: true,
        title: "Blocked blog",
        url: "https://blog.example/wal",
        domain: "blog.example",
        publisher: "Example",
        excerpt: "Snippet only excerpt.",
      },
      {
        id: "ev-3",
        taskId: "research-2",
        sourceId: "src-1",
        claim: "Checkpoints bound replay.",
        passage: "Checkpoints bound recovery time.",
        evidenceType: "quote",
        supportStatus: "supported",
        semanticSupport: "unclear",
        title: "Postgres WAL Internals",
        url: "https://postgresql.org/docs/wal",
        domain: "postgresql.org",
        publisher: "PostgreSQL",
        excerpt: "WAL guarantees durability.",
      },
    ],
    critic: {
      summary: "Citation check finished.",
      issues: [],
      failedTasks: [],
      revisionsIgnored: [],
      judgments: [],
      gaps: [],
    },
  };
}

test("bulk triage excludes snippet_only and injection_flagged/unclear passages while keeping live counts", () => {
  const collected = makeTriageCollected();
  const counts = collectTriageCounts(collected);
  assert.equal(counts.snippetOnly, 1);
  assert.equal(counts.injectionFlagged, 1);
  assert.equal(counts.unclear, 2);
  assert.equal(counts.injectionOrUnclear, 2);
  assert.deepEqual(
    counts.tasks.map((item) => item.id),
    ["research-1", "research-2"],
  );
  assert.deepEqual(
    counts.domains.map((item) => item.domain),
    ["blog.example", "postgresql.org"],
  );

  const snippetIds = matchingEvidenceIds(collected, isSnippetOnlyPassage);
  assert.deepEqual(snippetIds, ["ev-2"]);
  const flaggedIds = matchingEvidenceIds(collected, isInjectionOrUnclearPassage);
  assert.deepEqual(flaggedIds.sort(), ["ev-2", "ev-3"]);

  const afterSnippet = computeEvidenceSelection(
    collected,
    new Set(),
    excludeEvidenceIds(new Set(), snippetIds),
  );
  assert.equal(afterSnippet.includedEvidence, 2);
  assert.equal(afterSnippet.includedSources, 2);
  assert.equal(afterSnippet.canApprove, true);
  assert.equal(formatTriageCountLabel(afterSnippet.includedEvidence, afterSnippet.totalEvidence, "passage"), "2 included · 1 excluded");

  const afterFlagged = computeEvidenceSelection(
    collected,
    new Set(),
    excludeEvidenceIds(new Set(), flaggedIds),
  );
  assert.equal(afterFlagged.includedEvidence, 1);
  assert.deepEqual(Array.from(afterFlagged.effectiveExcludedEvidenceIds).sort(), ["ev-2", "ev-3"]);
  assert.equal(afterFlagged.canApprove, true);

  const restored = includeAllEvidence();
  const afterIncludeAll = computeEvidenceSelection(
    collected,
    restored.excludedSourceIds,
    restored.excludedEvidenceIds,
  );
  assert.equal(afterIncludeAll.includedEvidence, 3);
  assert.equal(afterIncludeAll.includedSources, 2);
  assert.equal(formatTriageCountLabel(3, 3, "passage"), "3 passages included");
});

test("task and domain filters hide non-matching sources and passages without changing exclusions", () => {
  const collected = makeTriageCollected();
  assert.equal(passageMatchesTriageFilter(collected.evidence[0], { taskId: "research-1" }), true);
  assert.equal(passageMatchesTriageFilter(collected.evidence[2], { taskId: "research-1" }), false);
  assert.equal(passageMatchesTriageFilter(collected.evidence[1], { domain: "blog.example" }), true);
  assert.equal(sourceMatchesTriageFilter(collected.sources[0], collected, { taskId: "research-2" }), true);
  assert.equal(sourceMatchesTriageFilter(collected.sources[1], collected, { taskId: "research-2" }), false);
  assert.equal(sourceMatchesTriageFilter(collected.sources[1], collected, { domain: "postgresql.org" }), false);

  const visible = collected.evidence.filter((item) =>
    passageMatchesTriageFilter(item, { taskId: "research-1", domain: "blog.example" }),
  );
  assert.deepEqual(
    visible.map((item) => item.id),
    ["ev-2"],
  );
});
