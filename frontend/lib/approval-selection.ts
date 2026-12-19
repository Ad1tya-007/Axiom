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
