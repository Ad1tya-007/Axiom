import type { ApprovalAuditEntry, PlanDiff, ToolCallRecord } from "./types";

export type ToolBadgeTone = "ok" | "warning" | "error" | "info";

export type ToolBadge = {
  label: string;
  tone: ToolBadgeTone;
};

export function shortHash(hash: string | null | undefined, length = 12): string {
  if (!hash) return "—";
  const cleaned = hash.trim();
  if (!cleaned) return "—";
  return cleaned.length <= length ? cleaned : cleaned.slice(0, length);
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}

export function toolCallStatusBadges(call: ToolCallRecord): ToolBadge[] {
  const badges: ToolBadge[] = [];
  if (call.policyBlocked) {
    badges.push({ label: "policy blocked", tone: "error" });
  } else if (call.status === "ok") {
    badges.push({ label: "ok", tone: "ok" });
  } else if (call.status === "failed") {
    badges.push({ label: call.errorClass ? `failed (${call.errorClass})` : "failed", tone: "error" });
  } else {
    badges.push({ label: "running", tone: "info" });
  }
  if (call.retryCount > 0) {
    badges.push({
      label: call.retryCount === 1 ? "retry" : `retry ×${call.retryCount}`,
      tone: "warning",
    });
  }
  if (call.cacheHits > 0) {
    badges.push({
      label: call.cacheHits === 1 ? "cache hit" : `cache hit ×${call.cacheHits}`,
      tone: "info",
    });
  }
  return badges;
}

export function formatPlanDiffSummary(diff: PlanDiff | null | undefined): string {
  if (!diff) return "";
  const parts: string[] = [];
  if (diff.added.length > 0) parts.push(`+${diff.added.length} added`);
  if (diff.removed.length > 0) parts.push(`-${diff.removed.length} removed`);
  if (diff.modified.length > 0) parts.push(`${diff.modified.length} edited`);
  return parts.join(" · ");
}

export function formatAuditHeadline(entry: ApprovalAuditEntry): string {
  if (entry.gate === "plan") {
    if (entry.status === "approved") return "Plan approved";
    if (entry.status === "revised") return "Plan re-planned";
    return "Plan awaiting approval";
  }
  if (entry.status === "approved") return "Evidence approved for synthesis";
  if (entry.status === "revised") return "Revision requested";
  return "Evidence awaiting approval";
}

export function formatAuditDetails(entry: ApprovalAuditEntry): string[] {
  const details: string[] = [];
  const diffSummary = formatPlanDiffSummary(entry.planDiff);
  if (diffSummary) details.push(`Plan edits: ${diffSummary}`);
  if (entry.allowedDomains && entry.allowedDomains.length > 0) {
    details.push(`Allowed domains: ${entry.allowedDomains.join(", ")}`);
  }
  if (entry.blockedDomains && entry.blockedDomains.length > 0) {
    details.push(`Blocked domains: ${entry.blockedDomains.join(", ")}`);
  }
  if (entry.excludedSourceIds.length > 0) {
    const n = entry.excludedSourceIds.length;
    details.push(`Excluded ${n} ${n === 1 ? "source" : "sources"}`);
  }
  if (entry.excludedEvidenceIds.length > 0 && entry.excludedSourceIds.length === 0) {
    const n = entry.excludedEvidenceIds.length;
    details.push(`Excluded ${n} ${n === 1 ? "passage" : "passages"}`);
  }
  if (entry.targetTaskIds.length > 0) {
    details.push(`Targeted tasks: ${entry.targetTaskIds.join(", ")}`);
  }
  if (entry.createdTaskIds.length > 0) {
    details.push(`Revision tasks: ${entry.createdTaskIds.join(", ")}`);
  }
  if (entry.note.trim()) {
    details.push(`Note: ${entry.note.trim()}`);
  }
  return details;
}
