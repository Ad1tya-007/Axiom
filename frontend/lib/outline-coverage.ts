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

function isExcluded(
  passage: CollectedPassage,
  excludedSourceIds: ReadonlySet<string>,
  excludedEvidenceIds: ReadonlySet<string>,
): boolean {
  return excludedEvidenceIds.has(passage.id) || excludedSourceIds.has(passage.sourceId);
}

function isConflictPassage(item: CollectedPassage, gapIds: ReadonlySet<string>): boolean {
  return (
    gapIds.has(item.id) ||
    item.injectionFlagged === true ||
    item.supportStatus === "snippet_only" ||
    item.supportStatus === "unsupported" ||
    item.semanticSupport === "unclear" ||
    item.semanticSupport === "contradicts"
  );
}

const CANONICAL_SECTIONS = new Set([
  "executive summary",
  "findings",
  "evidence",
  "disagreements and uncertainties",
  "limitations",
  "sources",
]);

function coverageFromHolding(input: {
  id: string;
  label: string;
  holding: CollectedPassage[];
  excludedSourceIds: ReadonlySet<string>;
  excludedEvidenceIds: ReadonlySet<string>;
  emptyNote: string;
  supportedNote: string;
}): OutlineCoverageItem {
  const remainingHolding = input.holding.filter(
    (passage) => !isExcluded(passage, input.excludedSourceIds, input.excludedEvidenceIds),
  );
  const excludedHolding = input.holding.filter((passage) =>
    isExcluded(passage, input.excludedSourceIds, input.excludedEvidenceIds),
  );
  const remainingSupported = remainingHolding.filter(isSupportedStatus);

  if (input.holding.length === 0) {
    return {
      id: input.id,
      label: input.label,
      state: "unlinked",
      holdingPassageIds: [],
      remainingPassageIds: [],
      excludedPassageIds: [],
      note: input.emptyNote,
    };
  }

  if (remainingSupported.length > 0) {
    return {
      id: input.id,
      label: input.label,
      state: "supported",
      holdingPassageIds: input.holding.map((passage) => passage.id),
      remainingPassageIds: remainingHolding.map((passage) => passage.id),
      excludedPassageIds: excludedHolding.map((passage) => passage.id),
      note: input.supportedNote,
    };
  }

  if (remainingHolding.length > 0) {
    return {
      id: input.id,
      label: input.label,
      state: "uncertain",
      holdingPassageIds: input.holding.map((passage) => passage.id),
      remainingPassageIds: remainingHolding.map((passage) => passage.id),
      excludedPassageIds: excludedHolding.map((passage) => passage.id),
      note: "The remaining holding passages are not critic-supported. Coverage is uncertain.",
    };
  }

  return {
    id: input.id,
    label: input.label,
    state: "unsupported",
    holdingPassageIds: input.holding.map((passage) => passage.id),
    remainingPassageIds: [],
    excludedPassageIds: excludedHolding.map((passage) => passage.id),
    note: "Every passage that held this outline item is excluded.",
  };
}

function canonicalCoverage(
  item: { id: string; label: string },
  collected: CollectedDossier | undefined,
  excludedSourceIds: ReadonlySet<string>,
  excludedEvidenceIds: ReadonlySet<string>,
): OutlineCoverageItem | null {
  const section = normalize(item.label);
  if (!CANONICAL_SECTIONS.has(section)) return null;

  const evidence = collected?.evidence ?? [];
  const findings = collected?.findings ?? [];
  const sources = collected?.sources ?? [];
  const gapIds = new Set((collected?.critic?.gaps ?? []).map((gap) => gap.evidenceId));

  if (section === "limitations") {
    return {
      id: item.id,
      label: item.label,
      state: "unlinked",
      holdingPassageIds: [],
      remainingPassageIds: [],
      excludedPassageIds: [],
      note: "Limitations are written after synthesis. No stored passage is treated as holding this section.",
    };
  }

  if (section === "executive summary") {
    const remainingFindings = findings.filter((finding) =>
      evidence.some(
        (passage) =>
          passage.taskId === finding.taskId &&
          !isExcluded(passage, excludedSourceIds, excludedEvidenceIds),
      ),
    );
    return {
      id: item.id,
      label: item.label,
      state: remainingFindings.length > 0 ? "uncertain" : findings.length > 0 ? "unsupported" : "unlinked",
      holdingPassageIds: evidence
        .filter((passage) => findings.some((finding) => finding.taskId === passage.taskId))
        .map((passage) => passage.id),
      remainingPassageIds: evidence
        .filter(
          (passage) =>
            findings.some((finding) => finding.taskId === passage.taskId) &&
            !isExcluded(passage, excludedSourceIds, excludedEvidenceIds),
        )
        .map((passage) => passage.id),
      excludedPassageIds: evidence
        .filter(
          (passage) =>
            findings.some((finding) => finding.taskId === passage.taskId) &&
            isExcluded(passage, excludedSourceIds, excludedEvidenceIds),
        )
        .map((passage) => passage.id),
      note:
        remainingFindings.length > 0
          ? "The executive summary is written after approval. Remaining findings are listed, and this section is not marked supported from passages alone."
          : findings.length > 0
            ? "Every finding passage is excluded, so the summary has no remaining stored basis."
            : "No findings are stored yet. Summary coverage is unknown.",
    };
  }

  if (section === "sources") {
    const remainingSources = sources.filter((source) => !excludedSourceIds.has(source.id));
    const holding = evidence.filter((passage) => sources.some((source) => source.id === passage.sourceId));
    return {
      id: item.id,
      label: item.label,
      state: sources.length === 0 ? "unlinked" : remainingSources.length > 0 ? "supported" : "unsupported",
      holdingPassageIds: holding.map((passage) => passage.id),
      remainingPassageIds: holding
        .filter((passage) => !isExcluded(passage, excludedSourceIds, excludedEvidenceIds))
        .map((passage) => passage.id),
      excludedPassageIds: holding
        .filter((passage) => isExcluded(passage, excludedSourceIds, excludedEvidenceIds))
        .map((passage) => passage.id),
      note:
        sources.length === 0
          ? "No sources are stored for this gate."
          : remainingSources.length > 0
            ? `${remainingSources.length} included ${remainingSources.length === 1 ? "source remains" : "sources remain"}.`
            : "Every collected source is excluded.",
    };
  }

  if (section === "disagreements and uncertainties") {
    const holding = evidence.filter((passage) => isConflictPassage(passage, gapIds));
    const remaining = holding.filter(
      (passage) => !isExcluded(passage, excludedSourceIds, excludedEvidenceIds),
    );
    if (holding.length === 0) {
      return {
        id: item.id,
        label: item.label,
        state: "unlinked",
        holdingPassageIds: [],
        remainingPassageIds: [],
        excludedPassageIds: [],
        note: "No disagreements or critic gaps were stored. This section is not marked supported.",
      };
    }
    return {
      id: item.id,
      label: item.label,
      state: remaining.length > 0 ? "uncertain" : "unlinked",
      holdingPassageIds: holding.map((passage) => passage.id),
      remainingPassageIds: remaining.map((passage) => passage.id),
      excludedPassageIds: holding
        .filter((passage) => isExcluded(passage, excludedSourceIds, excludedEvidenceIds))
        .map((passage) => passage.id),
      note:
        remaining.length > 0
          ? "Flagged or contradicting passages are still included. This section stays uncertain."
          : "The stored disagreement passages are excluded. Coverage of this section stays unknown.",
    };
  }

  if (section === "findings") {
    const findingTaskIds = new Set(findings.map((finding) => finding.taskId));
    return coverageFromHolding({
      id: item.id,
      label: item.label,
      holding: evidence.filter((passage) => findingTaskIds.has(passage.taskId)),
      excludedSourceIds,
      excludedEvidenceIds,
      emptyNote: "No finding passages are stored. Coverage is unknown.",
      supportedNote: "A remaining included finding passage still holds this section.",
    });
  }

  return coverageFromHolding({
    id: item.id,
    label: item.label,
    holding: evidence,
    excludedSourceIds,
    excludedEvidenceIds,
    emptyNote: "No evidence passages are stored. Coverage is unknown.",
    supportedNote: "A remaining included passage still holds the evidence section.",
  });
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
    const canonical = canonicalCoverage(
      item,
      input.collected,
      input.excludedSourceIds,
      input.excludedEvidenceIds,
    );
    if (canonical) return canonical;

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
