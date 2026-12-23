import type { ModelId, RunStatus } from "./types";

export const RUN_STATUS_FILTERS = [
  { value: "all", label: "All statuses" },
  { value: "running", label: "Running" },
  { value: "awaiting_review", label: "Awaiting review" },
  { value: "paused", label: "Paused" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
  { value: "queued", label: "Queued" },
  { value: "cancelled", label: "Cancelled" },
] as const;

export const RUN_MODEL_FILTERS = [
  { value: "all", label: "All models" },
  { value: "gpt-4o-mini", label: "gpt-4o-mini" },
  { value: "gpt-4.1-mini", label: "gpt-4.1-mini" },
  { value: "gpt-4o", label: "gpt-4o" },
  { value: "gpt-4.1", label: "gpt-4.1" },
] as const;

export type RunStatusFilter = (typeof RUN_STATUS_FILTERS)[number]["value"];
export type RunModelFilter = (typeof RUN_MODEL_FILTERS)[number]["value"];

export type RunsPageQuery = {
  q: string;
  status: RunStatusFilter;
  model: RunModelFilter;
};

const STATUS_VALUES = new Set<string>(RUN_STATUS_FILTERS.map((filter) => filter.value));
const MODEL_VALUES = new Set<string>(RUN_MODEL_FILTERS.map((filter) => filter.value));

export function parseRunStatusFilter(raw: string | null | undefined): RunStatusFilter {
  if (raw && STATUS_VALUES.has(raw) && raw !== "all") {
    return raw as RunStatusFilter;
  }
  return "all";
}

export function parseRunModelFilter(raw: string | null | undefined): RunModelFilter {
  if (raw && MODEL_VALUES.has(raw) && raw !== "all") {
    return raw as RunModelFilter;
  }
  return "all";
}

export function parseRunsPageQuery(params: {
  get(name: string): string | null;
}): RunsPageQuery {
  return {
    q: (params.get("q") ?? "").trim(),
    status: parseRunStatusFilter(params.get("status")),
    model: parseRunModelFilter(params.get("model")),
  };
}

export function hasActiveRunListFilters(query: RunsPageQuery): boolean {
  return Boolean(query.q) || query.status !== "all" || query.model !== "all";
}

export function buildRunsPageSearch(query: RunsPageQuery): string {
  const params = new URLSearchParams();
  if (query.q.trim()) params.set("q", query.q.trim());
  if (query.status !== "all") params.set("status", query.status);
  if (query.model !== "all") params.set("model", query.model);
  return params.toString();
}

export function buildRunsPageHref(pathname: string, query: RunsPageQuery): string {
  const search = buildRunsPageSearch(query);
  return search ? `${pathname}?${search}` : pathname;
}

export function listRunsQueryString(options?: {
  limit?: number;
  mine?: boolean;
  cursor?: string | null;
  q?: string;
  status?: string;
  model?: string;
}): string {
  const params = new URLSearchParams();
  params.set("limit", String(options?.limit ?? 20));
  if (options?.mine) params.set("mine", "true");
  if (options?.cursor) params.set("cursor", options.cursor);
  const q = options?.q?.trim();
  if (q) params.set("q", q);
  if (options?.status && options.status !== "all") params.set("status", options.status);
  if (options?.model && options.model !== "all") params.set("model", options.model);
  return params.toString();
}

export type RunsEmptyKind = "loading" | "workspace" | "matches" | "none";

export function resolveRunsEmptyKind(input: {
  loading: boolean;
  visibleCount: number;
  hasFilters: boolean;
  workspaceRunCount: number;
  totalRuns: number | null;
}): RunsEmptyKind {
  if (input.loading) return "loading";
  if (input.visibleCount > 0) return "none";
  if (input.hasFilters) return "matches";
  const total = input.totalRuns ?? input.workspaceRunCount;
  return total === 0 ? "workspace" : "matches";
}

export function isRunStatusFilter(value: string): value is RunStatus | "all" {
  return STATUS_VALUES.has(value);
}

export function isRunModelFilter(value: string): value is ModelId | "all" {
  return MODEL_VALUES.has(value);
}
