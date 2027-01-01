import type {
  ProvenanceEvidence,
  Report,
  ReportBlock,
  ReportCritic,
  ReportCriticGap,
  RunTrace,
  SharedReport,
  Source,
} from "./types";

export const CLAIM_MATCH_STRONG = 0.72;
export const CLAIM_MATCH_UNCERTAIN = 0.45;

export type ClaimMatchConfidence = "matched" | "uncertain" | "unmatched";

export type InspectableReport = Pick<
  Report | SharedReport,
  "summary" | "blocks" | "sources" | "limitations" | "critic" | "approvalAudit"
>;

export type ReportSentence = {
  id: string;
  text: string;
  sectionId: string;
  sectionLabel: string;
};

export type InspectedPassage = {
  evidence: ProvenanceEvidence;
  source: Source;
  score: number;
  confidence: Exclude<ClaimMatchConfidence, "unmatched">;
  excluded: boolean;
};

export type ClaimInspection = {
  sentence: ReportSentence;
  citedSources: Source[];
  passages: InspectedPassage[];
  criticGaps: Array<ReportCriticGap & { confidence: ClaimMatchConfidence }>;
  excludedCitedSourceIds: string[];
  confidence: ClaimMatchConfidence;
  note: string;
};

function stripCitationTokens(text: string): string {
  return text.replace(/\{\{[^{}]+\}\}/g, "").replace(/\s+/g, " ").trim();
}

function normalizeClaim(text: string): string {
  return stripCitationTokens(text)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

const STOPWORDS = new Set([
  "the",
  "and",
  "for",
  "that",
  "this",
  "with",
  "from",
  "into",
  "onto",
  "than",
  "then",
  "they",
  "them",
  "their",
  "have",
  "has",
  "had",
  "was",
  "were",
  "are",
  "been",
  "being",
  "not",
  "but",
  "its",
  "a",
  "an",
  "of",
  "to",
  "in",
  "on",
  "or",
  "as",
  "by",
  "at",
  "is",
  "it",
]);

export function citationIdsInText(text: string): string[] {
  const ids: string[] = [];
  const seen = new Set<string>();
  for (const match of text.matchAll(/\{\{([a-z0-9_-]+)\}\}/g)) {
    const id = match[1];
    if (!id || seen.has(id)) continue;
    seen.add(id);
    ids.push(id);
  }
  return ids;
}

export function splitInspectableSentences(text: string): string[] {
  const cleaned = (text ?? "").replace(/\s+/g, " ").trim();
  if (!cleaned) return [];
  const parts = cleaned
    .split(/(?<=[.!?])\s+(?=[A-Z0-9“"'{])/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
  const sentences: string[] = [];
  for (const part of parts) {
    const leading = part.match(/^((?:\{\{[^{}]+\}\}\s*)+)(.*)$/);
    if (sentences.length > 0 && leading) {
      sentences[sentences.length - 1] = `${sentences[sentences.length - 1]} ${leading[1].trim()}`;
      if (leading[2].trim()) sentences.push(leading[2].trim());
      continue;
    }
    sentences.push(part);
  }
  return sentences;
}

function headingId(block: Extract<ReportBlock, { type: "heading" }>): string {
  if (block.id?.trim()) return block.id.trim();
  return (
    block.text
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "section"
  );
}

function pushSentences(
  target: ReportSentence[],
  text: string,
  sectionId: string,
  sectionLabel: string,
) {
  for (const sentence of splitInspectableSentences(text)) {
    target.push({
      id: `${sectionId}-${target.length}`,
      text: sentence,
      sectionId,
      sectionLabel,
    });
  }
}

export function extractReportSentences(report: InspectableReport): ReportSentence[] {
  const sentences: ReportSentence[] = [];
  const summary = report.summary?.trim() ?? "";
  const blocks = report.blocks ?? [];
  const hasSummaryHeading = blocks.some(
    (block) =>
      block.type === "heading" &&
      (headingId(block) === "summary" || /summary/i.test(block.text)),
  );
  if (summary && !hasSummaryHeading) {
    pushSentences(sentences, summary, "summary", "Summary");
  }

  let sectionId = "body";
  let sectionLabel = "Report";
  for (const block of blocks) {
    if (block.type === "heading") {
      sectionId = headingId(block);
      sectionLabel = block.text;
      continue;
    }
    if (block.type === "paragraph") {
      pushSentences(sentences, block.text ?? "", sectionId, sectionLabel);
      continue;
    }
    if (block.type === "list") {
      for (const item of block.items ?? []) {
        pushSentences(sentences, item ?? "", sectionId, sectionLabel);
      }
      continue;
    }
    if (block.type === "callout") {
      const calloutId =
        block.tone === "findings"
          ? "findings"
          : block.tone === "limitation"
            ? "limits"
            : block.tone === "conflict"
              ? "conflict"
              : sectionId;
      pushSentences(
        sentences,
        block.body || block.text || "",
        calloutId,
        block.title || sectionLabel,
      );
      continue;
    }
    if (block.type === "table") {
      for (const row of block.rows ?? []) {
        pushSentences(sentences, row.join(" · "), sectionId, sectionLabel);
      }
    }
  }

  for (const item of report.limitations ?? []) {
    pushSentences(sentences, item, "limits", "Limitations");
  }
  return sentences;
}

function contentTokens(text: string): string[] {
  return normalizeClaim(text)
    .split(" ")
    .filter((token) => token.length > 2 && !STOPWORDS.has(token));
}

export function claimMatchScore(sentence: string, claim: string): number {
  const sentenceNorm = normalizeClaim(sentence);
  const claimNorm = normalizeClaim(claim);
  if (!sentenceNorm || !claimNorm) return 0;
  if (sentenceNorm.includes(claimNorm) || claimNorm.includes(sentenceNorm)) {
    const shorter = Math.min(sentenceNorm.length, claimNorm.length);
    const longer = Math.max(sentenceNorm.length, claimNorm.length);
    return shorter / longer >= 0.45 ? 1 : Math.max(0.72, shorter / longer);
  }
  const sentenceTokens = new Set(contentTokens(sentence));
  const claimTokens = contentTokens(claim);
  if (claimTokens.length === 0) return 0;
  let hits = 0;
  for (const token of claimTokens) {
    if (sentenceTokens.has(token)) hits += 1;
  }
  return hits / claimTokens.length;
}

export function classifyClaimMatch(score: number): ClaimMatchConfidence {
  if (score >= CLAIM_MATCH_STRONG) return "matched";
  if (score >= CLAIM_MATCH_UNCERTAIN) return "uncertain";
  return "unmatched";
}

function evidenceFromReport(report: InspectableReport): Array<{
  evidence: ProvenanceEvidence;
  source: Source;
}> {
  const rows: Array<{ evidence: ProvenanceEvidence; source: Source }> = [];
  for (const source of report.sources ?? []) {
    for (const evidence of source.provenance?.evidence ?? []) {
      rows.push({ evidence, source });
    }
  }
  return rows;
}

export function excludedIdsFromTrace(trace: RunTrace | undefined): {
  sourceIds: Set<string>;
  evidenceIds: Set<string>;
} {
  const sourceIds = new Set<string>();
  const evidenceIds = new Set<string>();
  if (!trace) return { sourceIds, evidenceIds };
  for (const source of trace.sources ?? []) {
    if (source.excluded) sourceIds.add(source.id);
  }
  for (const item of trace.evidence ?? []) {
    if (item.excluded) evidenceIds.add(item.id);
  }
  for (const approval of trace.approvals ?? []) {
    for (const id of approval.excludedSourceIds ?? []) sourceIds.add(id);
    for (const id of approval.excludedEvidenceIds ?? []) evidenceIds.add(id);
  }
  return { sourceIds, evidenceIds };
}

function inspectionNote(
  confidence: ClaimMatchConfidence,
  citedCount: number,
  passageCount: number,
): string {
  if (confidence === "matched") {
    return "A stored passage claim matches this sentence closely enough to inspect.";
  }
  if (confidence === "uncertain") {
    return "The closest stored claim only partly overlaps this sentence. Treat the join as uncertain.";
  }
  if (citedCount > 0) {
    return "This sentence cites sources, but no stored passage claim matches the wording. Cited sources are listed without claiming they support this sentence.";
  }
  if (passageCount === 0) {
    return "No stored passage claim matches this sentence.";
  }
  return "No stored passage claim matches this sentence.";
}

export function inspectClaim(input: {
  sentence: ReportSentence;
  report: InspectableReport;
  excludedSourceIds?: ReadonlySet<string>;
  excludedEvidenceIds?: ReadonlySet<string>;
}): ClaimInspection {
  const citedIds = citationIdsInText(input.sentence.text);
  const sourcesById = new Map((input.report.sources ?? []).map((source) => [source.id, source]));
  const citedSources = citedIds
    .map((id) => sourcesById.get(id))
    .filter((source): source is Source => Boolean(source));
  const excludedSources = input.excludedSourceIds ?? new Set<string>();
  const excludedEvidence = input.excludedEvidenceIds ?? new Set<string>();
  const excludedCitedSourceIds = citedIds.filter(
    (id) => excludedSources.has(id) || !sourcesById.has(id),
  );

  const passages: InspectedPassage[] = [];
  for (const row of evidenceFromReport(input.report)) {
    const cited = citedIds.includes(row.source.id);
    const score = claimMatchScore(input.sentence.text, row.evidence.claim);
    const confidence = classifyClaimMatch(score);
    if (confidence === "unmatched") continue;
    if (!cited && confidence !== "matched") continue;
    passages.push({
      evidence: row.evidence,
      source: row.source,
      score,
      confidence,
      excluded:
        excludedEvidence.has(row.evidence.id) || excludedSources.has(row.source.id),
    });
  }
  passages.sort((a, b) => b.score - a.score);

  const criticGaps: Array<ReportCriticGap & { confidence: ClaimMatchConfidence }> = [];
  for (const gap of input.report.critic?.gaps ?? []) {
    const byId = passages.find((item) => item.evidence.id === gap.evidenceId);
    const score = claimMatchScore(input.sentence.text, gap.claim);
    const confidence = byId?.confidence ?? classifyClaimMatch(score);
    if (confidence === "unmatched") continue;
    criticGaps.push({ ...gap, confidence });
  }

  const best = passages[0]?.confidence ?? "unmatched";
  const confidence: ClaimMatchConfidence =
    best === "matched" ? "matched" : best === "uncertain" ? "uncertain" : "unmatched";

  return {
    sentence: input.sentence,
    citedSources,
    passages,
    criticGaps,
    excludedCitedSourceIds,
    confidence,
    note: inspectionNote(confidence, citedSources.length, passages.length),
  };
}

export function sentencesMatchingClaim(
  sentences: ReportSentence[],
  claim: string,
): Array<ReportSentence & { confidence: ClaimMatchConfidence; score: number }> {
  return sentences
    .map((sentence) => {
      const score = claimMatchScore(sentence.text, claim);
      return { ...sentence, score, confidence: classifyClaimMatch(score) };
    })
    .filter((item) => item.confidence !== "unmatched")
    .sort((a, b) => b.score - a.score);
}

export function criticGapByEvidenceId(
  critic: ReportCritic | null | undefined,
  evidenceId: string,
): ReportCriticGap | undefined {
  return critic?.gaps.find((gap) => gap.evidenceId === evidenceId);
}

export function findSentenceByText(
  sentences: ReportSentence[],
  text: string,
): ReportSentence | undefined {
  const key = normalizeClaim(text);
  if (!key) return undefined;
  return sentences.find((sentence) => normalizeClaim(sentence.text) === key);
}
