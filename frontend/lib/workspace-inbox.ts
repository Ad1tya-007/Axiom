import type { Report, Run, RunsSummary } from "./types";

const ACTIVE_BACKEND_STATUSES = new Set([
  "CREATED",
  "PLANNING",
  "RUNNING",
  "SYNTHESIZING",
]);

function resolveBackendStatus(
  run: Pick<Run, "status" | "backendStatus" | "approval" | "phase">,
): string {
  const normalized = run.backendStatus?.trim().toUpperCase();
  if (normalized) return normalized;
  const phaseLower = (run.phase ?? "").toLowerCase();
  switch (run.status) {
    case "awaiting_review":
      if (run.approval?.gate === "plan" || phaseLower.includes("plan")) {
        return "WAITING_PLAN_APPROVAL";
      }
      return "WAITING_APPROVAL";
    case "completed":
      return "COMPLETED";
    case "failed":
      return "FAILED";
    case "paused":
      return "PAUSED";
    case "cancelled":
      return "CANCELLED";
    case "queued":
      return phaseLower.includes("plan") ? "PLANNING" : "CREATED";
    case "running":
    default:
      return phaseLower.includes("synth") ? "SYNTHESIZING" : "RUNNING";
  }
}

export type PendingReviewGateInfo = {
  gate: "plan" | "evidence";
  badgeLabel: string;
  actionLabel: string;
};

export function runReviewHref(runId: string): string {
  return `/runs/${encodeURIComponent(runId)}/review`;
}

export function pendingReviewNavHref(
  pendingRuns: readonly Pick<Run, "id">[],
): string {
  if (pendingRuns[0]) return runReviewHref(pendingRuns[0].id);
  return "/runs?status=awaiting_review";
}

export function isPendingApprovalRun(
  run: Pick<Run, "status" | "backendStatus" | "approval" | "phase">,
): boolean {
  const effective = resolveBackendStatus(run);
  return effective === "WAITING_PLAN_APPROVAL" || effective === "WAITING_APPROVAL";
}

export function pendingReviewGateInfo(
  run: Pick<Run, "status" | "backendStatus" | "approval" | "phase">,
): PendingReviewGateInfo {
  const effective = resolveBackendStatus(run);
  if (effective === "WAITING_PLAN_APPROVAL") {
    return {
      gate: "plan",
      badgeLabel: "Plan approval",
      actionLabel: "Review plan",
    };
  }
  return {
    gate: "evidence",
    badgeLabel: "Evidence review",
    actionLabel: "Review evidence",
  };
}

export function isRunDeletable(
  run: Pick<Run, "status" | "backendStatus" | "approval" | "phase">,
): boolean {
  return !ACTIVE_BACKEND_STATUSES.has(resolveBackendStatus(run));
}

export function getPendingReviewRuns(
  runs: readonly Run[],
  summaryPendingRuns?: readonly Run[],
): Run[] {
  const byId = new Map<string, Run>();
  for (const run of summaryPendingRuns ?? []) {
    byId.set(run.id, run);
  }
  // Local runs cache takes precedence so freshly resolved runs disappear immediately.
  for (const run of runs) {
    byId.set(run.id, run);
  }
  const pending: Run[] = [];
  for (const run of byId.values()) {
    if (isPendingApprovalRun(run)) {
      pending.push(run);
    }
  }
  pending.sort((a, b) => Date.parse(b.updatedAt || "") - Date.parse(a.updatedAt || ""));
  return pending;
}

export function resolvePendingReviewCount(
  runs: readonly Run[],
  summary: RunsSummary | null,
): number {
  if (!summary) {
    return runs.filter(isPendingApprovalRun).length;
  }
  const summaryIds = new Set((summary.pendingReviewRuns ?? []).map((item) => item.id));
  let resolvedLocally = 0;
  let addedLocally = 0;
  for (const run of runs) {
    const pendingNow = isPendingApprovalRun(run);
    if (summaryIds.has(run.id) && !pendingNow) {
      resolvedLocally += 1;
    } else if (!summaryIds.has(run.id) && pendingNow) {
      addedLocally += 1;
    }
  }
  return Math.max(0, summary.pendingReviewCount - resolvedLocally + addedLocally);
}

export function formatBadgeCount(count: number): string | null {
  if (count <= 0) return null;
  if (count > 99) return "99+";
  return String(count);
}

export type SampleStripStats = {
  totalRuns: number;
  completedRuns: number;
  medianDurationMs: number | null;
  cited: number;
  claims: number;
  reportCount: number;
  pendingReviewCount: number;
  hasSummary: boolean;
};

export function resolveSampleStripStats({
  runs,
  reports,
  summary,
}: {
  runs: readonly Run[];
  reports: readonly Report[];
  summary: RunsSummary | null;
}): SampleStripStats {
  const localDurations = runs
    .map((run) => run.durationMs ?? run.liveElapsedMs ?? null)
    .filter((value): value is number => value != null && Number.isFinite(value));
  const sorted = [...localDurations].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const localMedian =
    sorted.length === 0
      ? null
      : sorted.length % 2 === 1
        ? sorted[mid]
        : Math.round((sorted[mid - 1] + sorted[mid]) / 2);

  const localCited = reports.reduce((sum, report) => sum + report.citationCoverage.cited, 0);
  const localClaims = reports.reduce((sum, report) => sum + report.citationCoverage.claims, 0);

  if (summary) {
    return {
      totalRuns: Math.max(summary.totalRuns, runs.length),
      completedRuns: summary.completedRuns,
      medianDurationMs: summary.medianDurationMs ?? localMedian,
      cited: summary.citationCoverage.cited,
      claims: summary.citationCoverage.claims,
      reportCount: summary.citationCoverage.reportCount,
      pendingReviewCount: resolvePendingReviewCount(runs, summary),
      hasSummary: true,
    };
  }

  return {
    totalRuns: runs.length,
    completedRuns: runs.filter((run) => run.status === "completed").length,
    medianDurationMs: localMedian,
    cited: localCited,
    claims: localClaims,
    reportCount: reports.length,
    pendingReviewCount: runs.filter(isPendingApprovalRun).length,
    hasSummary: false,
  };
}
