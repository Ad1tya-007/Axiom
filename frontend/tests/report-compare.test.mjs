import assert from "node:assert/strict";
import test from "node:test";

import {
  alignReportSections,
  claimRewriteScore,
  compareReports,
  compareSources,
  defaultCompareTarget,
  extractReportSections,
  normalizeClaim,
  sourceKey,
} from "../lib/report-compare.ts";

const leftReport = {
  runId: "left",
  title: "Parent report",
  summary: "Replay restores committed pages. Checkpoints bound recovery time.",
  generatedAt: "2026-12-19T09:40:00Z",
  citationCoverage: { cited: 2, claims: 3 },
  outline: [],
  limitations: ["Demo sources only."],
  sources: [
    {
      id: "s1",
      title: "WAL notes",
      domain: "postgresql.org",
      url: "https://www.postgresql.org/docs/wal.html",
      publisher: "PostgreSQL",
      retrievedAt: "2026-12-19T09:00:00Z",
      excerpt: "WAL",
    },
    {
      id: "s2",
      title: "Shared paper",
      domain: "example.org",
      url: "https://example.org/shared",
      publisher: "Example",
      retrievedAt: "2026-12-19T09:00:00Z",
      excerpt: "Shared",
    },
  ],
  blocks: [
    { type: "callout", tone: "findings", title: "Key findings", body: "Crash recovery starts from the last checkpoint {{s1}}." },
    { type: "heading", id: "limits", text: "Limitations" },
    { type: "paragraph", text: "The sample does not measure replica lag." },
  ],
};

const rightReport = {
  runId: "right",
  title: "Follow-up report",
  summary: "Replay restores committed pages. Follow-up checks replica lag after promotion.",
  generatedAt: "2026-12-19T11:10:00Z",
  citationCoverage: { cited: 3, claims: 3 },
  outline: [],
  limitations: ["Replica timings are simulated."],
  sources: [
    {
      id: "s2b",
      title: "Shared paper",
      domain: "example.org",
      url: "https://example.org/shared/",
      publisher: "Example",
      retrievedAt: "2026-12-19T11:00:00Z",
      excerpt: "Shared",
    },
    {
      id: "s3",
      title: "Replica notes",
      domain: "example.net",
      url: "https://example.net/replica",
      publisher: "Example",
      retrievedAt: "2026-12-19T11:00:00Z",
      excerpt: "Replica",
    },
  ],
  blocks: [
    { type: "callout", tone: "findings", title: "Key findings", body: "Crash recovery starts from the last checkpoint." },
    { type: "heading", id: "limits", text: "Limitations" },
    { type: "paragraph", text: "Replica lag after promotion is still an open measurement." },
  ],
};

test("source overlap matches urls after trailing-slash normalization", () => {
  assert.equal(
    sourceKey({ url: "https://example.org/shared/", domain: "example.org", title: "Shared paper" }),
    sourceKey({ url: "https://example.org/shared", domain: "example.org", title: "Shared paper" }),
  );
  const overlap = compareSources(leftReport.sources, rightReport.sources);
  assert.equal(overlap.shared.length, 1);
  assert.equal(overlap.leftOnly.length, 1);
  assert.equal(overlap.rightOnly.length, 1);
  assert.equal(overlap.leftOnly[0].title, "WAL notes");
  assert.equal(overlap.rightOnly[0].title, "Replica notes");
});

test("aligned sections highlight claims that appear on only one side", () => {
  const sections = alignReportSections(leftReport, rightReport);
  const summary = sections.find((section) => section.id === "summary");
  assert.ok(summary);
  assert.equal(
    summary.left.some((claim) => claim.text.includes("Checkpoints bound") && claim.onlyOn === "left"),
    true,
  );
  assert.equal(
    summary.right.some((claim) => claim.text.includes("replica lag") && claim.onlyOn === "right"),
    true,
  );
  assert.equal(
    summary.left.some((claim) => claim.text.includes("committed pages") && claim.onlyOn == null),
    true,
  );
});

test("compareReports composes overlap and unique claims from existing payloads", () => {
  const comparison = compareReports(leftReport, rightReport);
  assert.equal(comparison.sourceOverlap.shared.length, 1);
  assert.equal(comparison.leftClaims.some((claim) => claim.onlyOn === "left"), true);
  assert.equal(comparison.rightClaims.some((claim) => claim.onlyOn === "right"), true);
  assert.equal(normalizeClaim("Crash recovery starts from the last checkpoint {{s1}}."), "crash recovery starts from the last checkpoint");
  assert.equal(extractReportSections(leftReport)[0].id, "summary");
});

test("extractReportSections merges a summary heading instead of duplicating it", () => {
  const report = {
    ...leftReport,
    summary: "The stored sources support the findings.",
    blocks: [
      { type: "heading", id: "summary", text: "Executive summary" },
      { type: "paragraph", text: "The stored sources support the findings." },
      { type: "heading", id: "findings", text: "Findings" },
      { type: "paragraph", text: "Crash recovery starts from the last checkpoint." },
    ],
  };
  const sections = extractReportSections(report);
  assert.equal(sections.filter((section) => section.id === "summary").length, 1);
  assert.equal(sections[0].label, "Executive summary");
  assert.equal(sections[0].claims.length, 1);
  const aligned = alignReportSections(report, {
    ...rightReport,
    summary: "The stored sources support the findings.",
    blocks: [
      { type: "heading", id: "summary", text: "Executive summary" },
      { type: "paragraph", text: "The stored sources support the findings." },
    ],
  });
  assert.equal(aligned.filter((section) => section.id === "summary").length, 1);
  assert.equal(aligned[0].left.length > 0, true);
  assert.equal(aligned[0].right.length > 0, true);
});

test("rewritten claims are marked uncertain instead of brand new", () => {
  const comparison = compareReports(
    {
      ...leftReport,
      summary: "Replay restores committed pages after a crash.",
      blocks: [],
      limitations: [],
    },
    {
      ...rightReport,
      summary: "Replay restores committed pages after crash recovery.",
      blocks: [],
      limitations: [],
    },
  );
  const rewritten = comparison.leftClaims.find((claim) => claim.text.includes("committed pages"));
  assert.ok(rewritten);
  assert.equal(rewritten.match, "rewritten");
  assert.equal(rewritten.onlyOn, null);
  assert.ok(claimRewriteScore(rewritten.text, rewritten.counterpart ?? "") >= 0.5);
});

test("defaultCompareTarget prefers a parent report, then a completed follow-up", () => {
  assert.equal(
    defaultCompareTarget({
      parentRun: { id: "parent-1", hasReport: true },
      followUps: [{ id: "child-1", hasReport: true }],
    }),
    "parent-1",
  );
  assert.equal(
    defaultCompareTarget({
      followUps: [
        { id: "child-running", hasReport: false },
        { id: "child-ready", hasReport: true },
      ],
    }),
    "child-ready",
  );
});
