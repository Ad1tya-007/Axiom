import type { CollectedDossier, CollectedPassage } from "./types";

export type OutlineCoverageState = "supported" | "uncertain" | "unsupported" | "unlinked";

export type OutlineCoverageItem = {
  id: string;
  label: string;
  state: OutlineCoverageState;
  holdingPassageIds: string[];
  remainingPassageIds: string[];
  excludedPassageIds: string[];
  note: string;
};

const STOPWORDS = new Set([
  "the",
  "and",
  "for",
  "that",
  "this",
  "with",
  "from",
  "what",
  "where",
  "which",
  "into",
  "key",
  "findings",
  "limitations",
  "methodology",
]);

function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function tokens(text: string): string[] {
  return normalize(text)
    .split(" ")
    .filter((token) => token.length > 2 && !STOPWORDS.has(token));
}

export function outlineOverlapScore(label: string, text: string): number {
  const labelTokens = tokens(label);
  if (labelTokens.length === 0) return 0;
  const haystack = new Set(tokens(text));
  let hits = 0;
  for (const token of labelTokens) {
    if (haystack.has(token)) hits += 1;
  }
  return hits / labelTokens.length;
}

function passageText(item: CollectedPassage): string {
  return `${item.claim} ${item.passage} ${item.title}`;
}

function isHoldingPassage(label: string, item: CollectedPassage, findingsText: string): boolean {
  const claimScore = outlineOverlapScore(label, item.claim);
  const passageScore = outlineOverlapScore(label, passageText(item));
  const findingScore = outlineOverlapScore(label, findingsText);
  if (claimScore >= 0.6) return true;
  if (claimScore >= 0.4 && passageScore >= 0.5) return true;
  if (findingScore >= 0.6 && claimScore >= 0.34) return true;
  return false;
}

function isUncertainLink(label: string, item: CollectedPassage): boolean {
  const claimScore = outlineOverlapScore(label, item.claim);
  const passageScore = outlineOverlapScore(label, passageText(item));
  return claimScore >= 0.34 || passageScore >= 0.4;
}

function isSupportedStatus(item: CollectedPassage): boolean {
  const support = item.semanticSupport || item.supportStatus;
  return support === "supported" || support === "supports";
}

export function deriveOutlineCoverage(input: {
  outline: { id: string; label: string }[];
  collected: CollectedDossier | undefined;
  excludedSourceIds: ReadonlySet<string>;
  excludedEvidenceIds: ReadonlySet<string>;
}): OutlineCoverageItem[] {
  const evidence = input.collected?.evidence ?? [];
  const findings = input.collected?.findings ?? [];

  return input.outline.map((item) => {
    const findingText = findings
      .filter((finding) => outlineOverlapScore(item.label, `${finding.title} ${finding.question} ${finding.summary}`) >= 0.4)
      .map((finding) => `${finding.title} ${finding.question} ${finding.summary}`)
      .join(" ");

    const holding = evidence.filter((passage) => isHoldingPassage(item.label, passage, findingText));
    const uncertain = evidence.filter(
      (passage) => !holding.includes(passage) && isUncertainLink(item.label, passage),
    );

    const remainingHolding = holding.filter(
      (passage) =>
        !input.excludedEvidenceIds.has(passage.id) && !input.excludedSourceIds.has(passage.sourceId),
    );
    const excludedHolding = holding.filter(
      (passage) =>
        input.excludedEvidenceIds.has(passage.id) || input.excludedSourceIds.has(passage.sourceId),
    );
    const remainingSupported = remainingHolding.filter(isSupportedStatus);

    if (holding.length === 0 && uncertain.length === 0) {
      return {
        id: item.id,
        label: item.label,
        state: "unlinked" as const,
        holdingPassageIds: [],
        remainingPassageIds: [],
        excludedPassageIds: [],
        note: "No passage claim is linked tightly enough to this outline item. Coverage is unknown.",
      };
    }

    if (holding.length === 0) {
      return {
        id: item.id,
        label: item.label,
        state: "uncertain" as const,
        holdingPassageIds: [],
        remainingPassageIds: uncertain
          .filter(
            (passage) =>
              !input.excludedEvidenceIds.has(passage.id) &&
              !input.excludedSourceIds.has(passage.sourceId),
          )
          .map((passage) => passage.id),
        excludedPassageIds: uncertain
          .filter(
            (passage) =>
              input.excludedEvidenceIds.has(passage.id) ||
              input.excludedSourceIds.has(passage.sourceId),
          )
          .map((passage) => passage.id),
        note: "Only loosely related passages were found. This item is not marked supported.",
      };
    }

    if (remainingSupported.length > 0) {
      return {
        id: item.id,
        label: item.label,
        state: "supported" as const,
        holdingPassageIds: holding.map((passage) => passage.id),
        remainingPassageIds: remainingHolding.map((passage) => passage.id),
        excludedPassageIds: excludedHolding.map((passage) => passage.id),
        note: "A remaining included passage still holds this outline item.",
      };
    }

    if (remainingHolding.length > 0) {
      return {
        id: item.id,
        label: item.label,
        state: "uncertain" as const,
        holdingPassageIds: holding.map((passage) => passage.id),
        remainingPassageIds: remainingHolding.map((passage) => passage.id),
        excludedPassageIds: excludedHolding.map((passage) => passage.id),
        note: "The remaining holding passages are not critic-supported. Coverage is uncertain.",
      };
    }

    return {
      id: item.id,
      label: item.label,
      state: "unsupported" as const,
      holdingPassageIds: holding.map((passage) => passage.id),
      remainingPassageIds: [],
      excludedPassageIds: excludedHolding.map((passage) => passage.id),
      note: "Every passage that held this outline item is excluded.",
    };
  });
}

export function reviewQueue(
  collected: CollectedDossier | undefined,
  excludedEvidenceIds: ReadonlySet<string>,
  excludedSourceIds: ReadonlySet<string>,
): CollectedPassage[] {
  return (collected?.evidence ?? []).filter((item) => {
    if (excludedEvidenceIds.has(item.id) || excludedSourceIds.has(item.sourceId)) return false;
    return (
      item.supportStatus === "snippet_only" ||
      item.injectionFlagged === true ||
      item.semanticSupport === "unclear" ||
      item.semanticSupport === "contradicts" ||
      item.supportStatus === "unsupported"
    );
  });
}
