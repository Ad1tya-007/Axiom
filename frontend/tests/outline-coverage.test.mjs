import assert from "node:assert/strict";
import test from "node:test";

import { deriveOutlineCoverage, reviewQueue } from "../lib/outline-coverage.ts";

const collected = {
  findings: [
    {
      taskId: "research-1",
      title: "WAL durability",
      question: "How does WAL preserve committed rows?",
      status: "completed",
      summary: "WAL records flush before commit.",
    },
  ],
  sources: [
    {
      id: "src-1",
      title: "Postgres WAL",
      domain: "postgresql.org",
      url: "https://postgresql.org/docs/wal",
      publisher: "PostgreSQL",
      retrievedAt: "2026-12-19T09:00:00Z",
      excerpt: "WAL",
      fetchStatus: "ok",
    },
  ],
  evidence: [
    {
      id: "ev-wal",
      taskId: "research-1",
      sourceId: "src-1",
      claim: "WAL records flush before a transaction commits",
      passage: "WAL is flushed before commit.",
      evidenceType: "quote",
      supportStatus: "supported",
      semanticSupport: "supports",
      title: "Postgres WAL",
      url: "https://postgresql.org/docs/wal",
      domain: "postgresql.org",
      publisher: "PostgreSQL",
      excerpt: "WAL",
    },
    {
      id: "ev-other",
      taskId: "research-1",
      sourceId: "src-1",
      claim: "Checkpoints bound crash recovery time",
      passage: "Recovery starts from the latest checkpoint.",
      evidenceType: "quote",
      supportStatus: "supported",
      semanticSupport: "supports",
      title: "Postgres WAL",
      url: "https://postgresql.org/docs/wal",
      domain: "postgresql.org",
      publisher: "PostgreSQL",
      excerpt: "WAL",
    },
    {
      id: "ev-gap",
      taskId: "research-1",
      sourceId: "src-1",
      claim: "A vendor blog says WAL is optional",
      passage: "The blog does not quote the source notes.",
      evidenceType: "quote",
      supportStatus: "snippet_only",
      semanticSupport: "contradicts",
      title: "Vendor blog",
      url: "https://example.org/blog",
      domain: "example.org",
      publisher: "Example",
      excerpt: "blog",
      injectionFlagged: false,
    },
  ],
  critic: null,
};

test("excluding the holding passage drops outline support", () => {
  const outline = [{ id: "wal", label: "WAL durability before commit" }];
  const before = deriveOutlineCoverage({
    outline,
    collected,
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(),
  });
  assert.equal(before[0].state, "supported");
  assert.deepEqual(before[0].holdingPassageIds, ["ev-wal"]);

  const after = deriveOutlineCoverage({
    outline,
    collected,
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(["ev-wal"]),
  });
  assert.equal(after[0].state, "unsupported");
  assert.match(after[0].note, /excluded/);
});

test("unrelated remaining passages do not keep an outline item supported", () => {
  const coverage = deriveOutlineCoverage({
    outline: [{ id: "wal", label: "WAL durability before commit" }],
    collected,
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(["ev-wal"]),
  });
  assert.equal(coverage[0].remainingPassageIds.includes("ev-other"), false);
  assert.equal(coverage[0].state, "unsupported");
});

test("outline items with no tight passage stay unlinked", () => {
  const coverage = deriveOutlineCoverage({
    outline: [{ id: "limits", label: "Office revision distributions" }],
    collected,
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(),
  });
  assert.equal(coverage[0].state, "unlinked");
});

test("canonical findings lose support after every holding passage is excluded", () => {
  const outline = [
    { id: "findings", label: "Findings" },
    { id: "evidence", label: "Evidence" },
    { id: "summary", label: "Executive summary" },
    { id: "limits", label: "Limitations" },
    { id: "sources", label: "Sources" },
  ];
  const before = deriveOutlineCoverage({
    outline,
    collected,
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(),
  });
  assert.equal(before.find((item) => item.id === "findings")?.state, "supported");
  assert.equal(before.find((item) => item.id === "evidence")?.state, "supported");
  assert.equal(before.find((item) => item.id === "summary")?.state, "uncertain");
  assert.equal(before.find((item) => item.id === "limits")?.state, "unlinked");
  assert.equal(before.find((item) => item.id === "sources")?.state, "supported");

  const afterPassages = deriveOutlineCoverage({
    outline,
    collected,
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(["ev-wal", "ev-other", "ev-gap"]),
  });
  assert.equal(afterPassages.find((item) => item.id === "findings")?.state, "unsupported");
  assert.equal(afterPassages.find((item) => item.id === "evidence")?.state, "unsupported");
  assert.equal(afterPassages.find((item) => item.id === "summary")?.state, "unsupported");
  assert.equal(afterPassages.find((item) => item.id === "sources")?.state, "supported");

  const afterSource = deriveOutlineCoverage({
    outline,
    collected,
    excludedSourceIds: new Set(["src-1"]),
    excludedEvidenceIds: new Set(),
  });
  assert.equal(afterSource.find((item) => item.id === "sources")?.state, "unsupported");
  assert.match(afterSource.find((item) => item.id === "sources")?.note ?? "", /excluded/);
});

test("review queue lists flagged snippet and contradicting passages", () => {
  const queue = reviewQueue(collected, new Set(), new Set());
  assert.deepEqual(
    queue.map((item) => item.id),
    ["ev-gap"],
  );
});
