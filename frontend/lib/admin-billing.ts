import type {
  AdminBillingAccountsQuery,
  AdminBillingConfig,
  AdminBillingWebhookStatus,
  AdminBillingWebhooksQuery,
  BillingSubscriptionStatus,
} from "./types";

export function buildAdminBillingAccountsQueryString(
  query: AdminBillingAccountsQuery,
): string {
  const params = new URLSearchParams();
  if (query.limit) params.set("limit", String(query.limit));
  if (query.cursor) params.set("cursor", query.cursor);
  if (query.planTier) params.set("planTier", query.planTier);
  if (query.status) params.set("status", query.status);
  if (query.q && query.q.trim()) params.set("q", query.q.trim());
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

export function buildAdminBillingWebhooksQueryString(
  query: AdminBillingWebhooksQuery,
): string {
  const params = new URLSearchParams();
  if (query.limit) params.set("limit", String(query.limit));
  if (query.cursor) params.set("cursor", query.cursor);
  if (query.status) params.set("status", query.status);
  if (query.eventType && query.eventType.trim()) {
    params.set("eventType", query.eventType.trim());
  }
  if (query.q && query.q.trim()) params.set("q", query.q.trim());
  if (query.sinceHours) params.set("sinceHours", String(query.sinceHours));
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

export function webhookStatusLabel(status: AdminBillingWebhookStatus): string {
  switch (status) {
    case "processed":
      return "Processed";
    case "ignored":
      return "Ignored";
    case "failed":
      return "Failed";
    case "processing":
      return "Processing";
    default:
      return status;
  }
}

export function webhookStatusTone(
  status: AdminBillingWebhookStatus,
): "success" | "warning" | "danger" | "neutral" {
  switch (status) {
    case "processed":
      return "success";
    case "failed":
      return "danger";
    case "processing":
      return "warning";
    case "ignored":
    default:
      return "neutral";
  }
}

export function subscriptionStatusTone(
  status: BillingSubscriptionStatus,
  cancelAtPeriodEnd: boolean,
): "success" | "warning" | "danger" | "neutral" {
  if (status === "past_due" || status === "unpaid") return "danger";
  if (cancelAtPeriodEnd || status === "incomplete") return "warning";
  if (status === "active" || status === "trialing") return "success";
  return "neutral";
}

export function countConfiguredPrices(config: AdminBillingConfig): number {
  return [
    config.proMonthlyConfigured,
    config.proAnnualConfigured,
    config.packSmallConfigured,
    config.packLargeConfigured,
  ].filter(Boolean).length;
}
