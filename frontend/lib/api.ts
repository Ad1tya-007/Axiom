import { buildApprovePayload, buildRevisePayload } from "@/lib/approval-selection";
import type {
  ActivityEvent,
  ApprovalDecisionOptions,
  ApprovePlanInput,
  EvaluationFixture,
  EvaluationRunRequest,
  EvaluationRunResponse,
  EvaluationScope,
  Graph,
  HealthStatus,
  Report,
  Run,
  RunConfig,
  RunTrace,
} from "@/lib/types";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "content-type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "The API is unreachable.");
  }
  if (!response.ok) {
    let message = response.statusText || "Request failed.";
    try {
      const body = (await response.json()) as { error?: { message?: string } };
      if (body.error?.message) message = body.error.message;
    } catch {
      /* Keep the status text. */
    }
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  const type = response.headers.get("content-type") ?? "";
  if (type.includes("application/json")) return (await response.json()) as T;
  return undefined as T;
}

export function getHealth() {
  return request<HealthStatus>("/health");
}

export function listRuns() {
  return request<{ runs: Run[]; nextCursor: string | null }>("/api/runs?limit=50");
}

export function getRun(id: string) {
  return request<Run>(`/api/runs/${id}`);
}

export function getGraph(id: string) {
  return request<Graph>(`/api/runs/${id}/graph`);
}

export function getReport(id: string) {
  return request<Report>(`/api/runs/${id}/report`);
}

export function getTrace(id: string) {
  return request<RunTrace>(`/api/runs/${id}/trace`);
}

export function createRun(question: string, config: RunConfig) {
  return request<Run>("/api/runs", {
    method: "POST",
    body: JSON.stringify({ question, config }),
  });
}

export function postControl(id: string, action: "pause" | "resume" | "cancel") {
  return request<Run>(`/api/runs/${id}/${action}`, { method: "POST" });
}

export function approveRun(
  id: string,
  note: string,
  snapshotHash?: string,
  options?: Pick<ApprovalDecisionOptions, "excludedSourceIds" | "excludedEvidenceIds">,
) {
  const payload = buildApprovePayload({
    note,
    snapshotHash,
    excludedSourceIds: options?.excludedSourceIds,
    excludedEvidenceIds: options?.excludedEvidenceIds,
  });
  return request<Run>(`/api/runs/${id}/approve`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function reviseRun(
  id: string,
  note: string,
  options?: { snapshotHash?: string; targetTaskIds?: string[] },
) {
  const payload = buildRevisePayload({
    note,
    snapshotHash: options?.snapshotHash,
    targetTaskIds: options?.targetTaskIds,
  });
  return request<Run>(`/api/runs/${id}/revise`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function approvePlan(id: string, input: ApprovePlanInput) {
  return request<Run>(`/api/runs/${id}/plan/approve`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function replanRun(id: string, note: string, planSnapshotHash?: string) {
  const payload = planSnapshotHash ? { note, planSnapshotHash } : { note };
  return request<Run>(`/api/runs/${id}/plan/replan`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getEvaluations(scope: EvaluationScope = "all") {
  return request<EvaluationFixture>(`/api/evaluations/results?scope=${encodeURIComponent(scope)}`);
}

export function runEvaluations(input: EvaluationRunRequest) {
  return request<EvaluationRunResponse>("/api/evaluations/run", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function downloadEvaluationsExport(scope: EvaluationScope = "all") {
  const response = await fetch(
    `${API_BASE}/api/evaluations/export?scope=${encodeURIComponent(scope)}`,
  );
  if (!response.ok) throw new ApiError(response.status, "Evaluation results could not be exported.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `axiom-evaluations-${scope}.ndjson`;
  link.click();
  URL.revokeObjectURL(url);
}

export async function downloadRunReport(id: string) {
  const response = await fetch(`${API_BASE}/api/runs/${id}/report/download`);
  if (!response.ok) throw new ApiError(response.status, "The report could not be downloaded.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `axiom-${id}.md`;
  link.click();
  URL.revokeObjectURL(url);
}

export async function downloadCollectedEvidence(id: string, format: "md" | "json" = "md") {
  const query = format === "json" ? "?format=json" : "";
  const response = await fetch(`${API_BASE}/api/runs/${id}/collected/download${query}`);
  if (!response.ok) throw new ApiError(response.status, "Collected evidence could not be downloaded.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `axiom-${id}-collected.${format}`;
  link.click();
  URL.revokeObjectURL(url);
}

export async function downloadRunTrace(id: string) {
  const response = await fetch(`${API_BASE}/api/runs/${id}/trace/download`);
  if (!response.ok) throw new ApiError(response.status, "The execution trace could not be downloaded.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `axiom-${id}-trace.json`;
  link.click();
  URL.revokeObjectURL(url);
}

export function eventsUrl(id: string, after?: number) {
  const query = after ? `?after=${after}` : "";
  return `${API_BASE}/api/runs/${id}/events${query}`;
}

export type { ActivityEvent };
