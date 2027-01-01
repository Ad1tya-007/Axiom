import type { Report, ReportBlock, Run, RunConfig, RunLineageRef, Source } from "./types";

function stripCitationTokens(text: string): string {
  return text.replace(/\{\{[^{}]+\}\}/g, "").replace(/\s+/g, " ").trim();
}

export type CompareSide = "left" | "right";

export type ComparedSource = {
  key: string;
  title: string;
  domain: string;
  url: string;
  onlyOn: CompareSide | null;
};

export type ClaimMatchKind = "shared" | "rewritten" | "unique";

export type ComparedClaim = {
  text: string;
  onlyOn: CompareSide | null;
  match: ClaimMatchKind;
  counterpart?: string;
};

export type AlignedSection = {
  id: string;
  label: string;
  left: ComparedClaim[];
  right: ComparedClaim[];
};

export type SourceOverlap = {
  shared: ComparedSource[];
  leftOnly: ComparedSource[];
  rightOnly: ComparedSource[];
};

export type ReportComparison = {
  sourceOverlap: SourceOverlap;
  sections: AlignedSection[];
  leftClaims: ComparedClaim[];
  rightClaims: ComparedClaim[];
};

export function defaultCompareTarget(input: {
  parentRun?: RunLineageRef | null;
  parentRunId?: string | null;
  followUps?: RunLineageRef[] | null;
}): string | null {
  const parentId = input.parentRun?.id ?? input.parentRunId ?? null;
  if (parentId && (input.parentRun?.hasReport ?? true)) return parentId;
  const child = (input.followUps ?? []).find((item) => item.hasReport);
  return child?.id ?? null;
}

export function comparableFollowUps(followUps: RunLineageRef[] | undefined): RunLineageRef[] {
  return (followUps ?? []).filter((item) => item.hasReport);
}

export function sourceKey(source: Pick<Source, "url" | "domain" | "title">): string {
  const raw = source.url?.trim() ?? "";
  if (raw) {
    try {
      const parsed = new URL(raw);
      parsed.hash = "";
      const path = parsed.pathname.replace(/\/+$/, "");
      return `${parsed.protocol}//${parsed.host.toLowerCase()}${path}${parsed.search}`.toLowerCase();
    } catch {
      return raw.toLowerCase();
    }
  }
  return `${(source.domain ?? "").trim().toLowerCase()}|${(source.title ?? "").trim().toLowerCase()}`;
}

export function normalizeClaim(text: string): string {
  return stripCitationTokens(text)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

export function splitClaims(text: string): string[] {
  const cleaned = stripCitationTokens(text);
  if (!cleaned) return [];
  return cleaned
    .split(/(?<=[.!?])\s+(?=[A-Z0-9“"'])/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
}

function blockText(block: ReportBlock): string[] {
  if (block.type === "paragraph") return splitClaims(block.text ?? "");
  if (block.type === "list") return (block.items ?? []).flatMap((item) => splitClaims(item ?? ""));
  if (block.type === "callout") return splitClaims(block.body || block.text || "");
  if (block.type === "table") {
    return (block.rows ?? []).flatMap((row) => splitClaims(row.join(" · ")));
  }
  return [];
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

type RawSection = { id: string; label: string; claims: string[] };

function mergeClaims(target: string[], incoming: string[]) {
  const seen = new Set(target.map(normalizeClaim).filter(Boolean));
  for (const claim of incoming) {
    const key = normalizeClaim(claim);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    target.push(claim);
  }
}

function uniquifySectionIds(sections: RawSection[]): RawSection[] {
  const seen = new Map<string, number>();
  return sections.map((section) => {
    const count = seen.get(section.id) ?? 0;
    seen.set(section.id, count + 1);
    if (count === 0) return section;
    return { ...section, id: `${section.id}-${count + 1}` };
  });
}

export function extractReportSections(report: Report): RawSection[] {
  const sections: RawSection[] = [];
  const summaryClaims = splitClaims(report.summary ?? "");
  const blocks = report.blocks ?? [];
  const hasSummaryHeading = blocks.some(
    (block) =>
      block.type === "heading" &&
      (headingId(block) === "summary" || /summary/i.test(block.text)),
  );
  if (summaryClaims.length > 0 && !hasSummaryHeading) {
    sections.push({ id: "summary", label: "Summary", claims: summaryClaims });
  }

  let current: RawSection | null = null;
  const pushCurrent = () => {
    if (current && current.claims.length > 0) sections.push(current);
    current = null;
  };

  for (const block of blocks) {
    if (block.type === "heading") {
      pushCurrent();
      current = { id: headingId(block), label: block.text, claims: [] };
      if (
        summaryClaims.length > 0 &&
        (current.id === "summary" || /summary/i.test(current.label))
      ) {
        mergeClaims(current.claims, summaryClaims);
      }
      continue;
    }
    const claims = blockText(block);
    if (claims.length === 0) continue;
    if (!current) {
      if (block.type === "callout" && block.tone === "findings") {
        current = { id: "findings", label: block.title || "Key findings", claims: [] };
      } else if (block.type === "callout" && block.tone === "limitation") {
        current = { id: "limits", label: block.title || "Limitations", claims: [] };
      } else if (block.type === "callout" && block.tone === "conflict") {
        current = { id: "conflict", label: block.title || "Conflicting sources", claims: [] };
      } else {
        current = { id: "body", label: "Report", claims: [] };
      }
    }
    mergeClaims(current.claims, claims);
  }
  pushCurrent();

  if ((report.limitations ?? []).length > 0) {
    const existing = sections.find((section) => section.id === "limits" || /limitation/i.test(section.label));
    const limitationClaims = report.limitations.flatMap((item) => splitClaims(item));
    if (existing) {
      for (const claim of limitationClaims) {
        if (!existing.claims.some((item) => normalizeClaim(item) === normalizeClaim(claim))) {
          existing.claims.push(claim);
        }
      }
    } else if (limitationClaims.length > 0) {
      sections.push({ id: "limits", label: "Limitations", claims: limitationClaims });
    }
  }

  return uniquifySectionIds(sections);
}

function claimSet(claims: string[]): Set<string> {
  return new Set(claims.map(normalizeClaim).filter(Boolean));
}

const CLAIM_STOPWORDS = new Set([
  "the",
  "and",
  "for",
  "that",
  "this",
  "with",
  "from",
  "into",
  "than",
  "then",
]);

function claimTokens(text: string): string[] {
  return normalizeClaim(text)
    .split(" ")
    .filter((token) => token.length > 2 && !CLAIM_STOPWORDS.has(token));
}

export function claimRewriteScore(left: string, right: string): number {
  const leftTokens = claimTokens(left);
  const rightTokens = new Set(claimTokens(right));
  if (leftTokens.length === 0 || rightTokens.size === 0) return 0;
  let hits = 0;
  for (const token of leftTokens) {
    if (rightTokens.has(token)) hits += 1;
  }
  return hits / Math.max(leftTokens.length, rightTokens.size);
}

function bestRewrite(text: string, others: string[]): { text: string; score: number } | null {
  let best: { text: string; score: number } | null = null;
  for (const candidate of others) {
    if (normalizeClaim(candidate) === normalizeClaim(text)) continue;
    const score = claimRewriteScore(text, candidate);
    if (score < 0.5) continue;
    if (!best || score > best.score) best = { text: candidate, score };
  }
  return best;
}

function markClaims(claims: string[], otherClaims: string[], side: CompareSide): ComparedClaim[] {
  const otherExact = claimSet(otherClaims);
  return claims.map((text) => {
    if (otherExact.has(normalizeClaim(text))) {
      return { text, onlyOn: null, match: "shared" as const };
    }
    const rewrite = bestRewrite(text, otherClaims);
    if (rewrite) {
      return {
        text,
        onlyOn: null,
        match: "rewritten" as const,
        counterpart: rewrite.text,
      };
    }
    return { text, onlyOn: side, match: "unique" as const };
  });
}

export function compareSources(left: Source[], right: Source[]): SourceOverlap {
  const leftMap = new Map<string, Source>();
  const rightMap = new Map<string, Source>();
  for (const source of left) leftMap.set(sourceKey(source), source);
  for (const source of right) rightMap.set(sourceKey(source), source);

  const shared: ComparedSource[] = [];
  const leftOnly: ComparedSource[] = [];
  const rightOnly: ComparedSource[] = [];

  for (const [key, source] of leftMap) {
    const item = {
      key,
      title: source.title,
      domain: source.domain,
      url: source.url,
      onlyOn: rightMap.has(key) ? null : ("left" as const),
    };
    if (item.onlyOn) leftOnly.push(item);
    else shared.push(item);
  }
  for (const [key, source] of rightMap) {
    if (leftMap.has(key)) continue;
    rightOnly.push({
      key,
      title: source.title,
      domain: source.domain,
      url: source.url,
      onlyOn: "right",
    });
  }
  return { shared, leftOnly, rightOnly };
}

function sectionLookup(sections: RawSection[]): Map<string, RawSection> {
  const map = new Map<string, RawSection>();
  for (const section of sections) {
    map.set(section.id, section);
    map.set(section.label.trim().toLowerCase(), section);
  }
  return map;
}

export function alignReportSections(left: Report, right: Report): AlignedSection[] {
  const leftSections = extractReportSections(left);
  const rightSections = extractReportSections(right);
  const rightLookup = sectionLookup(rightSections);
  const usedRight = new Set<RawSection>();
  const aligned: AlignedSection[] = [];

  for (const section of leftSections) {
    const match =
      rightLookup.get(section.id) ?? rightLookup.get(section.label.trim().toLowerCase()) ?? null;
    if (match) usedRight.add(match);
    aligned.push({
      id: section.id,
      label: section.label,
      left: markClaims(section.claims, match?.claims ?? [], "left"),
      right: markClaims(match?.claims ?? [], section.claims, "right"),
    });
  }

  for (const section of rightSections) {
    if (usedRight.has(section)) continue;
    aligned.push({
      id: section.id,
      label: section.label,
      left: [],
      right: section.claims.map((text) => ({
        text,
        onlyOn: "right" as const,
        match: "unique" as const,
      })),
    });
  }

  return aligned;
}

export function compareReports(left: Report, right: Report): ReportComparison {
  const leftClaimsRaw = extractReportSections(left).flatMap((section) => section.claims);
  const rightClaimsRaw = extractReportSections(right).flatMap((section) => section.claims);
  return {
    sourceOverlap: compareSources(left.sources ?? [], right.sources ?? []),
    sections: alignReportSections(left, right),
    leftClaims: markClaims(leftClaimsRaw, rightClaimsRaw, "left"),
    rightClaims: markClaims(rightClaimsRaw, leftClaimsRaw, "right"),
  };
}

export function configDiffers(
  left: Partial<RunConfig> | undefined,
  right: Partial<RunConfig> | undefined,
  field: keyof RunConfig,
): boolean {
  return String(left?.[field] ?? "") !== String(right?.[field] ?? "");
}

export function coverageLabel(report: Report | undefined): string {
  if (!report) return "—";
  const { cited, claims } = report.citationCoverage;
  if (claims <= 0) return "—";
  return `${cited}/${claims}`;
}

export function criticCount(
  report: Report | undefined,
  key: keyof NonNullable<Report["critic"]>["verdictCounts"],
): number | null {
  const counts = report?.critic?.verdictCounts;
  if (!counts) return null;
  return counts[key] ?? 0;
}

export function lineageHasComparableReport(run: Pick<Run, "hasReport" | "parentRun" | "parentRunId" | "followUps">): boolean {
  if (!run.hasReport) return false;
  if (run.parentRun?.hasReport || run.parentRunId) return true;
  return comparableFollowUps(run.followUps).length > 0;
}
