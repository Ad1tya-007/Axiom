import assert from "node:assert/strict";
import test from "node:test";

import {
  composerConfigFromRun,
  domainListToInput,
  followUpDraftFromCallout,
  hasLineage,
  compareHref,
  rerunHref,
  stripCitationTokens,
} from "../lib/run-actions.ts";
import { mergeListedRuns } from "../lib/workspace-state.ts";

test("rerunHref encodes the source run id for the research composer", () => {
  assert.equal(rerunHref("run/1"), "/research?rerun=run%2F1");
});

test("compareHref encodes both run ids for the comparison view", () => {
  assert.equal(compareHref("run/1", "run 2"), "/runs/run%2F1/compare?with=run%202");
});

test("followUpDraftFromCallout strips citation tokens and names the parent question", () => {
  const draft = followUpDraftFromCallout(
    "conflict",
    "Sources disagree on checkpoint timing {{src-1}}.",
    "How does Postgres replay WAL?",
  );
  assert.match(draft, /disagreement/);
  assert.match(draft, /How does Postgres replay WAL\?/);
  assert.equal(draft.includes("{{src-1}}"), false);
  assert.equal(stripCitationTokens("Keep {{abc}} this"), "Keep this");
});

test("composerConfigFromRun preserves guardrails and fills missing defaults", () => {
  const config = composerConfigFromRun({
    depth: "survey",
    sources: "primary",
    budget: "tight",
    model: "gpt-4o-mini",
    allowedDomains: ["postgresql.org"],
    blockedDomains: ["reddit.com"],
  });
  assert.equal(config.depth, "survey");
  assert.equal(config.model, "gpt-4o-mini");
  assert.deepEqual(config.allowedDomains, ["postgresql.org"]);
  assert.equal(domainListToInput(config.blockedDomains), "reddit.com");

  const fallback = composerConfigFromRun({});
  assert.equal(fallback.depth, "standard");
  assert.equal(fallback.budget, "standard");
  assert.equal(fallback.model, "gpt-4o-mini");
});

test("hasLineage detects parent links and follow-up counts", () => {
  assert.equal(hasLineage({ parentRunId: "parent-1" }), true);
  assert.equal(hasLineage({ followUpCount: 2 }), true);
  assert.equal(hasLineage({}), false);
});

test("mergeListedRuns preserves detail-only lineage fields from the cached run", () => {
  const detailed = {
    id: "child-1",
    parentRunId: "parent-1",
    question: "Follow up on WAL replay",
    status: "running",
    backendStatus: "RUNNING",
    phase: "Researching",
    sourceCount: 1,
    startedAt: "2026-12-19T10:00:00Z",
    updatedAt: "2026-12-19T10:02:00Z",
    completedAt: null,
    durationMs: null,
    config: { depth: "survey", sources: "primary", budget: "tight" },
    hasReport: false,
    parentRun: {
      id: "parent-1",
      question: "How does Postgres replay WAL?",
      status: "completed",
      hasReport: true,
      createdAt: "2026-12-19T09:00:00Z",
      completedAt: "2026-12-19T09:40:00Z",
      config: { depth: "survey" },
    },
    followUps: [],
    followUpContext: {
      parentRunId: "parent-1",
      parentQuestion: "How does Postgres replay WAL?",
      parentReportTitle: "WAL replay",
      parentSummary: "Replay restores committed pages.",
      unresolvedIssues: ["Compare copy-on-write filesystems."],
      limitations: ["Demo sources only."],
      includeParentSources: true,
      vettedSources: [],
    },
  };
  const listed = {
    ...detailed,
    parentRun: undefined,
    followUps: undefined,
    followUpContext: undefined,
    followUpCount: 0,
  };
  delete listed.parentRun;
  delete listed.followUps;
  delete listed.followUpContext;

  const merged = mergeListedRuns([detailed], [listed]);
  assert.equal(merged[0].parentRun?.id, "parent-1");
  assert.equal(merged[0].followUpContext?.parentRunId, "parent-1");
  assert.deepEqual(merged[0].followUps, []);
});
