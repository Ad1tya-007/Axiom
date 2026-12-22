import type { CollectedDossier } from "./types";

export const MAX_REVISION_TARGETS = 3;

export type EvidenceSelectionSummary = {
  totalSources: number;
  includedSources: number;
  totalEvidence: number;
  includedEvidence: number;
  excludedSourceIds: string[];
  directExcludedEvidenceIds: string[];
  cascadedEvidenceIds: Set<string>;
  effectiveExcludedEvidenceIds: Set<string>;
  canApprove: boolean;
  summaryLabel: string;
};

export function toggleIdInSet(current: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(current);
  if (next.has(id)) {
    next.delete(id);
  } else {
    next.add(id);
  }
  return next;
}

export function toggleTargetTaskId(
  current: readonly string[],
  taskId: string,
  max: number = MAX_REVISION_TARGETS,
): string[] {
  if (current.includes(taskId)) {
    return current.filter((item) => item !== taskId);
  }
  if (current.length >= max) {
    return [...current];
  }
  return [...current, taskId];
}

export function computeEvidenceSelection(
  collected: CollectedDossier | undefined,
  excludedSourceIds: ReadonlySet<string>,
  excludedEvidenceIds: ReadonlySet<string>,
): EvidenceSelectionSummary {
  const sources = collected?.sources ?? [];
  const evidence = collected?.evidence ?? [];

  const validSourceIds = new Set(sources.map((source) => source.id));
  const validEvidenceIds = new Set(evidence.map((item) => item.id));

  const activeExcludedSources = new Set<string>();
  for (const id of excludedSourceIds) {
    if (validSourceIds.has(id)) activeExcludedSources.add(id);
  }

  const activeDirectExcludedEvidence = new Set<string>();
  for (const id of excludedEvidenceIds) {
    if (validEvidenceIds.has(id)) activeDirectExcludedEvidence.add(id);
  }

  const cascadedEvidenceIds = new Set<string>();
  for (const item of evidence) {
    if (activeExcludedSources.has(item.sourceId)) {
      cascadedEvidenceIds.add(item.id);
    }
  }

  const effectiveExcludedEvidenceIds = new Set<string>([
    ...activeDirectExcludedEvidence,
    ...cascadedEvidenceIds,
  ]);

  const totalSources = sources.length;
  const includedSources = totalSources - activeExcludedSources.size;
  const totalEvidence = evidence.length;
  const includedEvidence = totalEvidence - effectiveExcludedEvidenceIds.size;

  const canApprove =
    (totalSources === 0 || includedSources > 0) &&
    (totalEvidence === 0 || includedEvidence > 0);

  const summaryLabel = `Synthesizing with ${includedSources} of ${totalSources} ${
    totalSources === 1 ? "source" : "sources"
  } · ${includedEvidence} of ${totalEvidence} ${
    totalEvidence === 1 ? "passage" : "passages"
  }`;

  return {
    totalSources,
    includedSources,
    totalEvidence,
    includedEvidence,
    excludedSourceIds: Array.from(activeExcludedSources).sort(),
    directExcludedEvidenceIds: Array.from(activeDirectExcludedEvidence).sort(),
    cascadedEvidenceIds,
    effectiveExcludedEvidenceIds,
    canApprove,
    summaryLabel,
  };
}

export function buildApprovePayload(input: {
  note: string;
  snapshotHash?: string;
  excludedSourceIds?: string[];
  excludedEvidenceIds?: string[];
}): Record<string, unknown> {
  const payload: Record<string, unknown> = { note: input.note };
  if (input.snapshotHash) {
    payload.snapshotHash = input.snapshotHash;
  }
  if (input.excludedSourceIds && input.excludedSourceIds.length > 0) {
    payload.excludedSourceIds = [...input.excludedSourceIds];
  }
  if (input.excludedEvidenceIds && input.excludedEvidenceIds.length > 0) {
    payload.excludedEvidenceIds = [...input.excludedEvidenceIds];
  }
  return payload;
}

export function buildRevisePayload(input: {
  note: string;
  snapshotHash?: string;
  targetTaskIds?: string[];
}): Record<string, unknown> {
  const payload: Record<string, unknown> = { note: input.note };
  if (input.snapshotHash) {
    payload.snapshotHash = input.snapshotHash;
  }
  if (input.targetTaskIds && input.targetTaskIds.length > 0) {
    payload.targetTaskIds = [...input.targetTaskIds];
  }
  return payload;
}

export type EvidenceTriageFilter = {
  taskId?: string | null;
  domain?: string | null;
};

export type EvidenceTriageCounts = {
  snippetOnly: number;
  injectionFlagged: number;
  unclear: number;
  injectionOrUnclear: number;
  tasks: { id: string; title: string; count: number }[];
  domains: { domain: string; count: number }[];
};

export function isSnippetOnlyPassage(item: { supportStatus: string }): boolean {
  return item.supportStatus === "snippet_only";
}

export function isInjectionFlaggedPassage(item: {
  injectionFlagged?: boolean;
}): boolean {
  return item.injectionFlagged === true;
}

export function isUnclearPassage(item: { semanticSupport?: string }): boolean {
  return item.semanticSupport === "unclear";
}

export function isInjectionOrUnclearPassage(item: {
  injectionFlagged?: boolean;
  semanticSupport?: string;
}): boolean {
  return isInjectionFlaggedPassage(item) || isUnclearPassage(item);
}

export function collectTriageCounts(
  collected: CollectedDossier | undefined,
): EvidenceTriageCounts {
  const evidence = collected?.evidence ?? [];
  const findings = collected?.findings ?? [];
  const findingTitles = new Map(findings.map((item) => [item.taskId, item.title]));
  const taskCounts = new Map<string, number>();
  const domainCounts = new Map<string, number>();
  let snippetOnly = 0;
  let injectionFlagged = 0;
  let unclear = 0;
  let injectionOrUnclear = 0;

  for (const item of evidence) {
    if (isSnippetOnlyPassage(item)) snippetOnly += 1;
    if (isInjectionFlaggedPassage(item)) injectionFlagged += 1;
    if (isUnclearPassage(item)) unclear += 1;
    if (isInjectionOrUnclearPassage(item)) injectionOrUnclear += 1;
    taskCounts.set(item.taskId, (taskCounts.get(item.taskId) ?? 0) + 1);
    const domain = item.domain.trim();
    if (domain) {
      domainCounts.set(domain, (domainCounts.get(domain) ?? 0) + 1);
    }
  }

  const tasks = Array.from(taskCounts.entries())
    .map(([id, count]) => ({
      id,
      title: findingTitles.get(id) || id,
      count,
    }))
    .sort((a, b) => a.id.localeCompare(b.id));

  const domains = Array.from(domainCounts.entries())
    .map(([domain, count]) => ({ domain, count }))
    .sort((a, b) => a.domain.localeCompare(b.domain));

  return {
    snippetOnly,
    injectionFlagged,
    unclear,
    injectionOrUnclear,
    tasks,
    domains,
  };
}

export function matchingEvidenceIds(
  collected: CollectedDossier | undefined,
  predicate: (item: CollectedDossier["evidence"][number]) => boolean,
): string[] {
  return (collected?.evidence ?? []).filter(predicate).map((item) => item.id);
}

export function excludeEvidenceIds(
  current: ReadonlySet<string>,
  ids: readonly string[],
): Set<string> {
  const next = new Set(current);
  for (const id of ids) next.add(id);
  return next;
}

export function includeAllEvidence(): {
  excludedSourceIds: Set<string>;
  excludedEvidenceIds: Set<string>;
} {
  return {
    excludedSourceIds: new Set(),
    excludedEvidenceIds: new Set(),
  };
}

export function passageMatchesTriageFilter(
  item: { taskId: string; domain: string },
  filter: EvidenceTriageFilter,
): boolean {
  if (filter.taskId && item.taskId !== filter.taskId) return false;
  if (filter.domain && item.domain !== filter.domain) return false;
  return true;
}

export function sourceMatchesTriageFilter(
  source: { id: string; domain: string },
  collected: CollectedDossier | undefined,
  filter: EvidenceTriageFilter,
): boolean {
  if (filter.domain && source.domain !== filter.domain) return false;
  if (!filter.taskId) return true;
  return (collected?.evidence ?? []).some(
    (item) => item.sourceId === source.id && item.taskId === filter.taskId,
  );
}

export function formatTriageCountLabel(included: number, total: number, noun: string): string {
  const excluded = Math.max(0, total - included);
  const plural = total === 1 ? noun : `${noun}s`;
  if (excluded === 0) {
    return `${included} ${plural} included`;
  }
  return `${included} included · ${excluded} excluded`;
}
