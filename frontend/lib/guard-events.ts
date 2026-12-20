import type { GuardEventsQuery } from "./types";

const DECISION_LABELS: Record<string, string> = {
  allow: "Allowed",
  reject: "Rejected",
  shadow_reject: "Shadow reject",
  error_reject: "Error (blocked)",
  error_allow: "Error (allowed)",
};

const DECISION_BADGE_STATUS: Record<string, "completed" | "failed" | "awaiting_review" | "queued"> = {
  allow: "completed",
  reject: "failed",
  shadow_reject: "awaiting_review",
  error_reject: "failed",
  error_allow: "awaiting_review",
};

const LAYER_LABELS: Record<string, string> = {
  deterministic: "Layer 1 · Deterministic",
  llm_gate: "Layer 2 · LLM gate",
  rate_limit: "Rate limit",
  secondary_input: "Layer 3 · Secondary input",
  demo_skip: "Demo bypass",
};

export function buildGuardEventsQueryString(query?: GuardEventsQuery): string {
  const params = new URLSearchParams();
  if (!query) return "";
  if (typeof query.limit === "number" && Number.isFinite(query.limit) && query.limit > 0) {
    params.set("limit", String(Math.floor(query.limit)));
  }
  if (query.cursor && query.cursor.trim()) {
    params.set("cursor", query.cursor.trim());
  }
  if (query.decision && query.decision.trim()) {
    params.set("decision", query.decision.trim());
  }
  if (query.layer && query.layer.trim()) {
    params.set("layer", query.layer.trim());
  }
  if (query.reason && query.reason.trim()) {
    params.set("reason", query.reason.trim());
  }
  if (query.mode && query.mode.trim()) {
    params.set("mode", query.mode.trim());
  }
  if (query.userId && query.userId.trim()) {
    params.set("userId", query.userId.trim());
  }
  if (query.q && query.q.trim()) {
    params.set("q", query.q.trim());
  }
  if (
    typeof query.sinceHours === "number" &&
    Number.isFinite(query.sinceHours) &&
    query.sinceHours > 0
  ) {
    params.set("sinceHours", String(Math.floor(query.sinceHours)));
  }
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

export function decisionLabel(decision: string): string {
  return DECISION_LABELS[decision] ?? formatReason(decision);
}

export function decisionBadgeStatus(
  decision: string,
): "completed" | "failed" | "awaiting_review" | "queued" {
  return DECISION_BADGE_STATUS[decision] ?? "queued";
}

export function layerLabel(layer: string): string {
  return LAYER_LABELS[layer] ?? formatReason(layer);
}

export function formatReason(reason: string): string {
  const cleaned = reason.trim();
  if (!cleaned) return "—";
  const words = cleaned.replaceAll("_", " ").split(/\s+/).filter(Boolean);
  if (words.length === 0) return "—";
  const [first, ...rest] = words;
  return [first[0].toUpperCase() + first.slice(1), ...rest].join(" ");
}

export function shortHash(sha256: string, length: number = 12): string {
  const cleaned = sha256.trim();
  if (!cleaned) return "—";
  return cleaned.slice(0, Math.max(4, length));
}

export function formatConfidence(confidence: number | null | undefined): string {
  if (typeof confidence !== "number" || !Number.isFinite(confidence)) return "—";
  return `${Math.round(confidence * 100)}%`;
}

export function formatLatencyMs(latencyMs: number | null | undefined): string {
  if (typeof latencyMs !== "number" || !Number.isFinite(latencyMs)) return "—";
  if (latencyMs < 1000) return `${Math.round(latencyMs)} ms`;
  return `${(latencyMs / 1000).toFixed(1)} s`;
}
