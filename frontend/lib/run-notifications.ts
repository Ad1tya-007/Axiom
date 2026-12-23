import type { Run } from "./types";

export type EffectiveRunStatus =
  | "CREATED"
  | "PLANNING"
  | "WAITING_PLAN_APPROVAL"
  | "RUNNING"
  | "PAUSED"
  | "WAITING_APPROVAL"
  | "SYNTHESIZING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED";

export type NotificationKind = "success" | "warning" | "error" | "info";

export type RunNotificationPayload = {
  dedupeKey: string;
  runId: string;
  status: EffectiveRunStatus;
  kind: NotificationKind;
  title: string;
  description: string;
  meta?: string;
  actionLabel: string;
  actionHref: string;
  /** Auto-dismiss timeout in ms, or null for persistent action-required/error toasts. */
  durationMs: number | null;
};

export type ObserveRunsOptions = {
  pathname?: string | null;
  ownerId?: string | null;
  suppress?: boolean;
};

export type ObserveRunsResult = {
  notifications: RunNotificationPayload[];
  resolvedRunIds: string[];
};

const KNOWN_BACKEND_STATUSES = new Set<EffectiveRunStatus>([
  "CREATED",
  "PLANNING",
  "WAITING_PLAN_APPROVAL",
  "RUNNING",
  "PAUSED",
  "WAITING_APPROVAL",
  "SYNTHESIZING",
  "COMPLETED",
  "FAILED",
  "CANCELLED",
]);

const ACTIVE_RUN_STATUSES = new Set<EffectiveRunStatus>([
  "CREATED",
  "PLANNING",
  "RUNNING",
  "SYNTHESIZING",
]);

const TERMINAL_RUN_STATUSES = new Set<EffectiveRunStatus>([
  "COMPLETED",
  "CANCELLED",
]);

const APPROVAL_RUN_STATUSES = new Set<EffectiveRunStatus>([
  "WAITING_PLAN_APPROVAL",
  "WAITING_APPROVAL",
]);

type RunStatusSource = Pick<Run, "status" | "backendStatus" | "approval" | "phase">;
type RunNotificationSource = Pick<
  Run,
  | "id"
  | "question"
  | "status"
  | "backendStatus"
  | "approval"
  | "phase"
  | "hasReport"
  | "errorSummary"
  | "updatedAt"
>;

function parseTimestampMs(iso: string | null | undefined): number {
  if (!iso) return Number.NaN;
  return Date.parse(iso);
}

function isOlderTimestamp(knownMs: number, incomingMs: number): boolean {
  return Number.isFinite(knownMs) && Number.isFinite(incomingMs) && incomingMs < knownMs;
}

export function resolveEffectiveRunStatus(run: RunStatusSource): EffectiveRunStatus {
  const normalized = run.backendStatus?.trim().toUpperCase();
  if (normalized && KNOWN_BACKEND_STATUSES.has(normalized as EffectiveRunStatus)) {
    return normalized as EffectiveRunStatus;
  }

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

export function isActiveRunStatus(status: EffectiveRunStatus): boolean {
  return ACTIVE_RUN_STATUSES.has(status);
}

export function isNonTerminalRunStatus(status: EffectiveRunStatus): boolean {
  return !TERMINAL_RUN_STATUSES.has(status);
}

export function hasActiveRuns(runs: readonly RunStatusSource[]): boolean {
  return runs.some((run) => isActiveRunStatus(resolveEffectiveRunStatus(run)));
}

export function hasNonTerminalRuns(runs: readonly RunStatusSource[]): boolean {
  return runs.some((run) => isNonTerminalRunStatus(resolveEffectiveRunStatus(run)));
}

export function extractViewedRunExecutionId(pathname: string | null | undefined): string | null {
  if (!pathname) return null;
  const match = pathname.match(/^\/runs\/([^/]+)\/?$/);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

export function extractViewedRunReportId(pathname: string | null | undefined): string | null {
  if (!pathname) return null;
  const match = pathname.match(/^\/runs\/([^/]+)\/report\/?$/);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

export function extractViewedRunReviewId(pathname: string | null | undefined): string | null {
  if (!pathname) return null;
  const match = pathname.match(/^\/runs\/([^/]+)\/review\/?$/);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

export function shouldSuppressRunNotification(
  runId: string,
  pathname: string | null | undefined,
): boolean {
  const viewedRunId =
    extractViewedRunExecutionId(pathname) ?? extractViewedRunReviewId(pathname);
  return viewedRunId !== null && viewedRunId === runId;
}

export function formatPromptSnippet(text: string | null | undefined, maxLength = 96): string {
  const normalized = (text ?? "").replace(/\s+/g, " ").trim();
  if (!normalized) return "Untitled research run";
  if (normalized.length <= maxLength) return normalized;
  const slice = normalized.slice(0, maxLength - 1);
  const lastSpace = slice.lastIndexOf(" ");
  const cut = lastSpace >= Math.floor(maxLength * 0.6) ? slice.slice(0, lastSpace) : slice;
  return `${cut.trimEnd()}…`;
}

export function buildRunNotification(
  run: RunNotificationSource,
): RunNotificationPayload | null {
  const status = resolveEffectiveRunStatus(run);
  const encodedId = encodeURIComponent(run.id);
  const description = formatPromptSnippet(run.question);
  const dedupeKey = `run:${run.id}:${status}:${run.updatedAt || "unknown"}`;

  switch (status) {
    case "COMPLETED":
      return {
        dedupeKey,
        runId: run.id,
        status,
        kind: "success",
        title: "Research completed",
        description,
        actionLabel: run.hasReport ? "View report" : "View run",
        actionHref: run.hasReport ? `/runs/${encodedId}/report` : `/runs/${encodedId}`,
        durationMs: 8000,
      };
    case "FAILED": {
      const errorDetail = run.errorSummary?.replace(/\s+/g, " ").trim();
      return {
        dedupeKey,
        runId: run.id,
        status,
        kind: "error",
        title: "Research run failed",
        description,
        ...(errorDetail ? { meta: formatPromptSnippet(errorDetail, 110) } : {}),
        actionLabel: "Inspect run",
        actionHref: `/runs/${encodedId}`,
        durationMs: null,
      };
    }
    case "WAITING_PLAN_APPROVAL":
      return {
        dedupeKey,
        runId: run.id,
        status,
        kind: "warning",
        title: "Plan ready for approval",
        description,
        actionLabel: "Review plan",
        actionHref: `/runs/${encodedId}/review`,
        durationMs: null,
      };
    case "WAITING_APPROVAL":
      return {
        dedupeKey,
        runId: run.id,
        status,
        kind: "warning",
        title: "Evidence ready for approval",
        description,
        actionLabel: "Review evidence",
        actionHref: `/runs/${encodedId}/review`,
        durationMs: null,
      };
    case "PAUSED":
      return {
        dedupeKey,
        runId: run.id,
        status,
        kind: "info",
        title: "Research run paused",
        description,
        actionLabel: "View run",
        actionHref: `/runs/${encodedId}`,
        durationMs: 6000,
      };
    case "CANCELLED":
      return {
        dedupeKey,
        runId: run.id,
        status,
        kind: "info",
        title: "Research run cancelled",
        description,
        actionLabel: "View run",
        actionHref: `/runs/${encodedId}`,
        durationMs: 6000,
      };
    case "CREATED":
    case "PLANNING":
    case "RUNNING":
    case "SYNTHESIZING":
    default:
      return null;
  }
}

type TrackedRunEntry = {
  status: EffectiveRunStatus;
  updatedAtMs: number;
};

export class RunStatusTracker {
  private ownerId: string | null = null;
  private hydrated = false;
  private tracked = new Map<string, TrackedRunEntry>();
  private notified = new Map<string, number>();

  getOwnerId(): string | null {
    return this.ownerId;
  }

  isHydrated(): boolean {
    return this.hydrated;
  }

  reset(nextOwnerId: string | null = null): void {
    this.ownerId = nextOwnerId;
    this.hydrated = false;
    this.tracked.clear();
    this.notified.clear();
  }

  seed(runs: readonly RunNotificationSource[], ownerId?: string | null): void {
    if (ownerId !== undefined && ownerId !== this.ownerId) {
      this.reset(ownerId);
    }
    for (const run of runs) {
      this.recordEntry(run);
    }
    this.hydrated = true;
  }

  recordSilent(run: RunNotificationSource): void {
    const entry = this.recordEntry(run);
    if (!entry) return;
    const payload = buildRunNotification(run);
    if (payload) {
      this.notified.set(`${run.id}:${entry.status}`, entry.updatedAtMs);
    }
  }

  observe(
    runs: readonly RunNotificationSource[],
    options: ObserveRunsOptions = {},
  ): ObserveRunsResult {
    if (options.ownerId !== undefined && options.ownerId !== this.ownerId) {
      this.reset(options.ownerId);
      this.seed(runs, options.ownerId);
      return { notifications: [], resolvedRunIds: [] };
    }

    if (!this.hydrated) {
      this.seed(runs);
      return { notifications: [], resolvedRunIds: [] };
    }

    const notifications: RunNotificationPayload[] = [];
    const resolvedRunIds: string[] = [];

    for (const run of runs) {
      const nextStatus = resolveEffectiveRunStatus(run);
      const nextUpdatedAtMs = parseTimestampMs(run.updatedAt);
      const prev = this.tracked.get(run.id);

      if (!prev) {
        this.tracked.set(run.id, { status: nextStatus, updatedAtMs: nextUpdatedAtMs });
        continue;
      }

      if (isOlderTimestamp(prev.updatedAtMs, nextUpdatedAtMs)) {
        continue;
      }

      this.tracked.set(run.id, { status: nextStatus, updatedAtMs: nextUpdatedAtMs });

      if (prev.status === nextStatus) {
        continue;
      }

      if (APPROVAL_RUN_STATUSES.has(prev.status)) {
        resolvedRunIds.push(run.id);
      }

      const payload = buildRunNotification(run);
      if (!payload) {
        continue;
      }

      const key = `${run.id}:${nextStatus}`;
      const lastNotifiedAtMs = this.notified.get(key);
      if (lastNotifiedAtMs !== undefined) {
        const canReNotify =
          !TERMINAL_RUN_STATUSES.has(nextStatus) &&
          Number.isFinite(nextUpdatedAtMs) &&
          Number.isFinite(lastNotifiedAtMs) &&
          nextUpdatedAtMs > lastNotifiedAtMs;
        if (!canReNotify) {
          continue;
        }
      }

      this.notified.set(key, nextUpdatedAtMs);

      if (options.suppress || shouldSuppressRunNotification(run.id, options.pathname)) {
        continue;
      }

      notifications.push(payload);
    }

    return { notifications, resolvedRunIds };
  }

  private recordEntry(run: RunNotificationSource): TrackedRunEntry | null {
    const nextStatus = resolveEffectiveRunStatus(run);
    const nextUpdatedAtMs = parseTimestampMs(run.updatedAt);
    const existing = this.tracked.get(run.id);
    if (existing && isOlderTimestamp(existing.updatedAtMs, nextUpdatedAtMs)) {
      return null;
    }
    const entry: TrackedRunEntry = {
      status: nextStatus,
      updatedAtMs: nextUpdatedAtMs,
    };
    this.tracked.set(run.id, entry);
    return entry;
  }
}
