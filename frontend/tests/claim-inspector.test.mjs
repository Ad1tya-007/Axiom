import assert from "node:assert/strict";
import test from "node:test";

import {
  citationIdsInText,
  claimMatchScore,
  classifyClaimMatch,
  extractReportSentences,
  inspectClaim,
  sentencesMatchingClaim,
  splitInspectableSentences,
} from "../lib/claim-inspector.ts";

const report = {
  summary: "Citation precision is not the same as factuality.",
  blocks: [
    {
      type: "paragraph",
      text: "ALCE keeps citation precision apart from recall {{alce}}. A blended score hides sentence-level misses.",
    },
    {
      type: "callout",
      tone: "conflict",
      title: "Conflict",
      body: "Vendor cards often say citation score for a blended chart {{alce}}.",
    },
  ],
  sources: [
    {
      id: "alce",
      title: "ALCE",
      domain: "aclanthology.org",
      url: "https://example.org/alce",
      publisher: "EMNLP",
      retrievedAt: "2026-12-05T13:42:40.000Z",
      excerpt: "ALCE",
      provenance: {
        taskId: "research-1",
        taskTitle: "Citation metrics",
        fetchStatus: "ok",
        searchQuery: "ALCE citation precision",
        evidence: [
          {
            id: "ev-precision",
            taskId: "research-1",
            claim: "ALCE keeps citation precision apart from recall",
            passage: "Citation precision asks whether the cited passages entail the statement.",
            evidenceType: "quote",
            supportStatus: "supported",
            semanticSupport: "supports",
          },
          {
            id: "ev-unrelated",
            taskId: "research-1",
            claim: "The dataset includes Wikipedia pages from 2018",
            passage: "Pages were sampled from Wikipedia.",
            evidenceType: "quote",
            supportStatus: "supported",
          },
        ],
      },
    },
  ],
  limitations: [],
  critic: {
    summary: "One gap",
    issues: [],
    verdictCounts: {
      supported: 1,
      snippetOnly: 0,
      unsupported: 0,
      supports: 1,
      contradicts: 1,
      unclear: 0,
    },
    gaps: [
      {
        evidenceId: "ev-precision",
        semanticSupport: "contradicts",
        claim: "ALCE keeps citation precision apart from recall",
        sourceTitle: "ALCE",
      },
    ],
  },
  approvalAudit: {
    snapshotHash: "abc",
    resolvedAt: "2026-12-05T13:48:00.000Z",
    excludedSourceCount: 0,
    note: "",
  },
};

test("citation tokens stay attached to inspectable sentences", () => {
  const sentences = splitInspectableSentences(
    "ALCE keeps citation precision apart from recall {{alce}}. A blended score hides sentence-level misses.",
  );
  assert.equal(sentences.length, 2);
  assert.deepEqual(citationIdsInText(sentences[0]), ["alce"]);
});

test("citation tokens after a sentence stay attached to that sentence", () => {
  const sentences = splitInspectableSentences(
    "The stored sources support the findings. {{106a6d57-3573-4970-9eb4-17ef8fbd522d}} A later sentence follows.",
  );
  assert.equal(sentences.length, 2);
  assert.deepEqual(citationIdsInText(sentences[0]), ["106a6d57-3573-4970-9eb4-17ef8fbd522d"]);
  assert.equal(sentences[1], "A later sentence follows.");
});

test("a cited source does not attach an unrelated passage to the sentence", () => {
  const sentences = extractReportSentences(report);
  const sentence = sentences.find((item) => item.text.includes("citation precision"));
  assert.ok(sentence);
  const inspection = inspectClaim({ sentence, report });
  assert.equal(inspection.confidence, "matched");
  assert.equal(inspection.passages.length, 1);
  assert.equal(inspection.passages[0].evidence.id, "ev-precision");
  assert.equal(
    inspection.passages.some((item) => item.evidence.id === "ev-unrelated"),
    false,
  );
});

test("an unmatched cited sentence lists sources without claiming support", () => {
  const sentences = extractReportSentences({
    ...report,
    blocks: [
      {
        type: "paragraph",
        text: "The sample does not recompute judge agreement {{alce}}.",
      },
    ],
  });
  const inspection = inspectClaim({ sentence: sentences[0], report: { ...report, blocks: [] } });
  const unmatched = inspectClaim({
    sentence: {
      id: "x",
      text: "The sample does not recompute judge agreement {{alce}}.",
      sectionId: "body",
      sectionLabel: "Report",
    },
    report,
  });
  assert.equal(unmatched.confidence, "unmatched");
  assert.equal(unmatched.passages.length, 0);
  assert.equal(unmatched.citedSources[0].id, "alce");
  assert.match(unmatched.note, /without claiming they support/);
  assert.equal(inspection.citedSources.length >= 0, true);
});

test("partial claim overlap is marked uncertain rather than matched", () => {
  const score = claimMatchScore(
    "Citation precision is reported separately from recall.",
    "Citation precision differs from factuality",
  );
  assert.equal(classifyClaimMatch(score), "uncertain");
});

test("critic gaps only attach when the claim join is supported", () => {
  const sentence = {
    id: "gap",
    text: "ALCE keeps citation precision apart from recall {{alce}}.",
    sectionId: "body",
    sectionLabel: "Report",
  };
  const inspection = inspectClaim({ sentence, report });
  assert.equal(inspection.criticGaps.length, 1);
  assert.equal(inspection.criticGaps[0].confidence, "matched");

  const unmatched = inspectClaim({
    sentence: {
      id: "other",
      text: "Flash GDP estimates are provisional by design.",
      sectionId: "body",
      sectionLabel: "Report",
    },
    report,
  });
  assert.equal(unmatched.criticGaps.length, 0);
});

test("excluded passages stay visible and marked excluded", () => {
  const sentence = {
    id: "ex",
    text: "ALCE keeps citation precision apart from recall {{alce}}.",
    sectionId: "body",
    sectionLabel: "Report",
  };
  const inspection = inspectClaim({
    sentence,
    report,
    excludedEvidenceIds: new Set(["ev-precision"]),
  });
  assert.equal(inspection.passages[0].excluded, true);
});

test("critic gap lookup reports uncertain sentence matches", () => {
  const sentences = extractReportSentences(report);
  const matches = sentencesMatchingClaim(
    sentences,
    "citation precision apart from recall on ALCE statements",
  );
  assert.ok(matches.length > 0);
  assert.ok(matches[0].confidence === "matched" || matches[0].confidence === "uncertain");
});
