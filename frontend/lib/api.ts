import { buildApprovePayload, buildRevisePayload } from "@/lib/approval-selection";
import { listRunsQueryString } from "@/lib/run-list-query";
import {
  buildAdminBillingAccountsQueryString,
  buildAdminBillingWebhooksQueryString,
} from "@/lib/admin-billing";
import { buildGuardEventsQueryString } from "@/lib/guard-events";
import { buildEventsUrl } from "@/lib/sse-stream";
import type {
  ActivityEvent,
  AdminBillingAccountsQuery,
  AdminBillingAccountsResponse,
  AdminBillingOverview,
  AdminBillingWebhooksQuery,
  AdminBillingWebhooksResponse,
  ApprovalDecisionOptions,
  ApprovePlanInput,
  AuthSession,
  AuthUser,
  BillingCatalog,
  BillingSummary,
  CheckoutRequest,
  CheckoutResponse,
  CheckoutSyncResponse,
  EvaluationFixture,
  EvaluationRunRequest,
  EvaluationRunResponse,
  EvaluationScope,
  Graph,
  GuardEventsQuery,
  GuardEventsResponse,
  GuardrailProfile,
  GuardrailProfileCreateInput,
  GuardrailProfileUpdateInput,
  HealthStatus,
  PortalResponse,
  Report,
  Run,
  RunConfig,
  RunsSummary,
  RunTrace,
  SeedDocument,
  ShareRevokeResult,
  ShareStatus,
  SharedReport,
  SseTicketResponse,
} from "@/lib/types";

/** Same-origin API proxy base for browser REST, auth, and download requests. */
export const API_BASE = "";

/** Direct backend API origin for long-lived EventSource SSE streams (bypasses Vercel proxy timeout). */
export const SSE_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "").replace(/\/+$/, "");

export type ApiErrorMeta = {
  reason?: string;
  layer?: string;
  suggestion?: string;
  retryAfter?: number;
  plan?: string;
  feature?: string;
  requested?: string;
  runsUsed?: number;
  runsLimit?: number;
  creditBalance?: number;
  periodEnd?: string;
  requiredPlan?: string;
  upgradePath?: string;
  portalPath?: string;
};

export class ApiError extends Error {
  status: number;
  code?: string;
  reason?: string;
  layer?: string;
  suggestion?: string;
  retryAfter?: number;
  plan?: string;
  feature?: string;
  requested?: string;
  runsUsed?: number;
  runsLimit?: number;
  creditBalance?: number;
  periodEnd?: string;
  requiredPlan?: string;
  upgradePath?: string;
  portalPath?: string;

  constructor(status: number, message: string, code?: string, meta?: ApiErrorMeta) {
    super(message);
    this.status = status;
    this.code = code;
    this.reason = meta?.reason;
    this.layer = meta?.layer;
    this.suggestion = meta?.suggestion;
    this.retryAfter = meta?.retryAfter;
    this.plan = meta?.plan;
    this.feature = meta?.feature;
    this.requested = meta?.requested;
    this.runsUsed = meta?.runsUsed;
    this.runsLimit = meta?.runsLimit;
    this.creditBalance = meta?.creditBalance;
    this.periodEnd = meta?.periodEnd;
    this.requiredPlan = meta?.requiredPlan;
    this.upgradePath = meta?.upgradePath;
    this.portalPath = meta?.portalPath;
  }
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function subscribeUnauthorized(listener: UnauthorizedListener) {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(path: string) {
  if (
    path.startsWith("/api/auth/login") ||
    path.startsWith("/api/auth/signup") ||
    path.startsWith("/api/auth/session") ||
    path.startsWith("/api/auth/forgot-password") ||
    path.startsWith("/api/auth/reset-password")
  ) {
    return;
  }
  unauthorizedListeners.forEach((listener) => listener());
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  const hasBody = init?.body !== undefined && init?.body !== null;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: "include",
      headers: {
        ...(hasBody && !(init?.body instanceof FormData)
          ? { "content-type": "application/json" }
          : {}),
        ...init?.headers,
      },
    });
  } catch {
    throw new ApiError(0, "The API is unreachable.");
  }
  if (!response.ok) {
    let message = response.statusText || "Request failed.";
    let code: string | undefined;
    const meta: ApiErrorMeta = {};
    const retryHeader = response.headers.get("retry-after");
    if (retryHeader) {
      const parsedRetry = Number.parseInt(retryHeader, 10);
      if (Number.isFinite(parsedRetry) && parsedRetry > 0) {
        meta.retryAfter = parsedRetry;
      }
    }
    try {
      const body = (await response.json()) as {
        error?: {
          code?: string;
          message?: string;
          reason?: string;
          layer?: string;
          suggestion?: string;
          retryAfter?: number;
          plan?: string;
          feature?: string;
          requested?: string;
          runsUsed?: number;
          runsLimit?: number;
          creditBalance?: number;
          periodEnd?: string;
          requiredPlan?: string;
          upgradePath?: string;
          portalPath?: string;
        };
      };
      if (body.error?.message) message = body.error.message;
      if (body.error?.code) code = body.error.code;
      if (typeof body.error?.reason === "string") meta.reason = body.error.reason;
      if (typeof body.error?.layer === "string") meta.layer = body.error.layer;
      if (typeof body.error?.suggestion === "string" && body.error.suggestion.trim()) {
        meta.suggestion = body.error.suggestion.trim();
      }
      if (typeof body.error?.retryAfter === "number" && Number.isFinite(body.error.retryAfter)) {
        meta.retryAfter = body.error.retryAfter;
      }
      if (typeof body.error?.plan === "string") meta.plan = body.error.plan;
      if (typeof body.error?.feature === "string") meta.feature = body.error.feature;
      if (typeof body.error?.requested === "string") meta.requested = body.error.requested;
      if (typeof body.error?.runsUsed === "number") meta.runsUsed = body.error.runsUsed;
      if (typeof body.error?.runsLimit === "number") meta.runsLimit = body.error.runsLimit;
      if (typeof body.error?.creditBalance === "number") meta.creditBalance = body.error.creditBalance;
      if (typeof body.error?.periodEnd === "string") meta.periodEnd = body.error.periodEnd;
      if (typeof body.error?.requiredPlan === "string") meta.requiredPlan = body.error.requiredPlan;
      if (typeof body.error?.upgradePath === "string") meta.upgradePath = body.error.upgradePath;
      if (typeof body.error?.portalPath === "string") meta.portalPath = body.error.portalPath;
    } catch {
      /* Keep the status text. */
    }
    if (response.status === 401) {
      notifyUnauthorized(path);
    }
    throw new ApiError(response.status, message, code, meta);
  }
  if (response.status === 204) return undefined as T;
  const type = response.headers.get("content-type") ?? "";
  if (type.includes("application/json")) return (await response.json()) as T;
  return undefined as T;
}

export function getHealth() {
  return request<HealthStatus>("/api/health");
}

export function getAuthSession() {
  return request<AuthSession>("/api/auth/session");
}

export function getMe() {
  return request<{ user: AuthUser }>("/api/auth/me");
}

export function signupWithEmail(input: {
  email: string;
  password: string;
  name?: string;
}) {
  return request<{ user: AuthUser }>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({
      email: input.email,
      password: input.password,
      ...(input.name?.trim() ? { name: input.name.trim() } : {}),
    }),
  });
}

export function loginWithEmail(input: { email: string; password: string }) {
  return request<{ user: AuthUser }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function logoutSession() {
  return request<{ ok: boolean }>("/api/auth/logout", {
    method: "POST",
  });
}

export function changePassword(input: {
  currentPassword?: string;
  newPassword: string;
}) {
  return request<{ ok: boolean }>("/api/auth/change-password", {
    method: "POST",
    body: JSON.stringify({
      ...(input.currentPassword ? { currentPassword: input.currentPassword } : {}),
      newPassword: input.newPassword,
    }),
  });
}

export function forgotPassword(input: { email: string }) {
  return request<{ message: string }>("/api/auth/forgot-password", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function resetPassword(input: { token: string; newPassword: string }) {
  return request<{ ok: boolean }>("/api/auth/reset-password", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function listRuns(options?: {
  limit?: number;
  mine?: boolean;
  cursor?: string | null;
  q?: string;
  status?: string;
  model?: string;
  signal?: AbortSignal;
}) {
  return request<{ runs: Run[]; nextCursor: string | null }>(
    `/api/runs?${listRunsQueryString(options)}`,
    options?.signal ? { signal: options.signal } : undefined,
  );
}

export function getRunsSummary(options?: { mine?: boolean }) {
  const params = new URLSearchParams();
  if (options?.mine) params.set("mine", "true");
  const qs = params.toString();
  return request<RunsSummary>(`/api/runs/summary${qs ? `?${qs}` : ""}`);
}

export function getRun(id: string) {
  return request<Run>(`/api/runs/${id}`);
}

export function deleteRun(id: string) {
  return request<void>(`/api/runs/${id}`, { method: "DELETE" });
}

export function getGraph(id: string) {
  return request<Graph>(`/api/runs/${id}/graph`);
}

export function getReport(id: string) {
  return request<Report>(`/api/runs/${id}/report`);
}

export function getRunShare(id: string) {
  return request<ShareStatus>(`/api/runs/${id}/share`);
}

export function createRunShare(id: string, rotate = false) {
  return request<ShareStatus>(`/api/runs/${id}/share`, {
    method: "POST",
    body: JSON.stringify({ rotate }),
  });
}

export function revokeRunShare(id: string) {
  return request<ShareRevokeResult>(`/api/runs/${id}/share`, {
    method: "DELETE",
  });
}

export function getSharedReport(token: string) {
  return request<SharedReport>(`/api/share/${encodeURIComponent(token)}`);
}

async function fetchMarkdown(path: string, errorMessage: string) {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
  });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized(path);
    throw new ApiError(response.status, errorMessage);
  }
  return response.text();
}

export function fetchRunReportMarkdown(id: string) {
  return fetchMarkdown(
    `/api/runs/${id}/report/download`,
    "The report Markdown could not be loaded.",
  );
}

export function fetchSharedReportMarkdown(token: string) {
  return fetchMarkdown(
    `/api/share/${encodeURIComponent(token)}/download`,
    "The shared report Markdown could not be loaded.",
  );
}

export function getTrace(id: string) {
  return request<RunTrace>(`/api/runs/${id}/trace`);
}

export function createRun(
  question: string,
  config: RunConfig,
  options?: { parentRunId?: string; includeParentSources?: boolean },
) {
  return request<Run>("/api/runs", {
    method: "POST",
    body: JSON.stringify({
      question,
      config,
      ...(options?.parentRunId ? { parentRunId: options.parentRunId } : {}),
      ...(options?.includeParentSources != null
        ? { includeParentSources: options.includeParentSources }
        : {}),
    }),
  });
}

export function createFollowUp(
  runId: string,
  question: string,
  options?: { config?: RunConfig; includeParentSources?: boolean },
) {
  return request<Run>(`/api/runs/${runId}/follow-up`, {
    method: "POST",
    body: JSON.stringify({
      question,
      ...(options?.config ? { config: options.config } : {}),
      includeParentSources: options?.includeParentSources ?? true,
    }),
  });
}

export function extractSeedDocument(file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<SeedDocument>("/api/runs/seed-documents/extract", {
    method: "POST",
    body,
  });
}

export function listProfiles() {
  return request<{ profiles: GuardrailProfile[] }>("/api/profiles");
}

export function createProfile(input: GuardrailProfileCreateInput) {
  return request<GuardrailProfile>("/api/profiles", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function updateProfile(id: string, input: GuardrailProfileUpdateInput) {
  return request<GuardrailProfile>(`/api/profiles/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

export function deleteProfile(id: string) {
  return request<void>(`/api/profiles/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function createEventsTicket(id: string) {
  return request<SseTicketResponse>(`/api/runs/${id}/events-ticket`, {
    method: "POST",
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
  return request<EvaluationFixture>(
    `/api/evaluations/results?scope=${encodeURIComponent(scope)}`,
  );
}

export function runEvaluations(input: EvaluationRunRequest) {
  return request<EvaluationRunResponse>("/api/evaluations/run", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function getGuardEvents(query?: GuardEventsQuery) {
  const qs = buildGuardEventsQueryString(query);
  return request<GuardEventsResponse>(`/api/admin/guard-events${qs}`);
}

export function getBillingPlans() {
  return request<BillingCatalog>("/api/billing/plans");
}

export function getBillingSummary() {
  return request<BillingSummary>("/api/billing/summary");
}

export function createBillingCheckout(
  input: CheckoutRequest,
  options?: { idempotencyKey?: string },
) {
  return request<CheckoutResponse>("/api/billing/checkout", {
    method: "POST",
    headers: options?.idempotencyKey
      ? { "Idempotency-Key": options.idempotencyKey }
      : undefined,
    body: JSON.stringify(input),
  });
}

export function syncBillingCheckout(sessionId: string) {
  return request<CheckoutSyncResponse>("/api/billing/checkout/sync", {
    method: "POST",
    body: JSON.stringify({ sessionId }),
  });
}

export function createBillingPortal() {
  return request<PortalResponse>("/api/billing/portal", {
    method: "POST",
  });
}

export function downloadGuardEventsExport(query?: Omit<GuardEventsQuery, "cursor">) {
  const qs = buildGuardEventsQueryString(query);
  return downloadFile(
    `/api/admin/guard-events/export${qs}`,
    "axiom-guard-events.ndjson",
    "Guardrail audit events could not be exported.",
  );
}

export function getAdminBillingOverview() {
  return request<AdminBillingOverview>("/api/admin/billing/overview");
}

export function getAdminBillingAccounts(query: AdminBillingAccountsQuery = {}) {
  const qs = buildAdminBillingAccountsQueryString(query);
  return request<AdminBillingAccountsResponse>(`/api/admin/billing/accounts${qs}`);
}

export function getAdminBillingWebhooks(query: AdminBillingWebhooksQuery = {}) {
  const qs = buildAdminBillingWebhooksQueryString(query);
  return request<AdminBillingWebhooksResponse>(`/api/admin/billing/webhooks${qs}`);
}

async function downloadFile(path: string, filename: string, errorMessage: string) {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
  });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized(path);
    throw new ApiError(response.status, errorMessage);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function downloadEvaluationsExport(scope: EvaluationScope = "all") {
  return downloadFile(
    `/api/evaluations/export?scope=${encodeURIComponent(scope)}`,
    `axiom-evaluations-${scope}.ndjson`,
    "Evaluation results could not be exported.",
  );
}

export function downloadRunReport(id: string) {
  return downloadFile(
    `/api/runs/${id}/report/download`,
    `axiom-${id}.md`,
    "The report could not be downloaded.",
  );
}

export function downloadSharedReport(token: string) {
  return downloadFile(
    `/api/share/${encodeURIComponent(token)}/download`,
    "axiom-shared-report.md",
    "The shared report could not be downloaded.",
  );
}

export function downloadCollectedEvidence(id: string, format: "md" | "json" = "md") {
  const query = format === "json" ? "?format=json" : "";
  return downloadFile(
    `/api/runs/${id}/collected/download${query}`,
    `axiom-${id}-collected.${format}`,
    "Collected evidence could not be downloaded.",
  );
}

export function downloadRunTrace(id: string) {
  return downloadFile(
    `/api/runs/${id}/trace/download`,
    `axiom-${id}-trace.json`,
    "The execution trace could not be downloaded.",
  );
}

export function eventsUrl(id: string, after?: number, ticket?: string) {
  return buildEventsUrl(SSE_BASE, id, after, ticket);
}

export type { ActivityEvent };
