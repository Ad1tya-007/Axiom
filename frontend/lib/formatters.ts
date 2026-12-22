const timeZone = "Asia/Kolkata";

export function formatTimestamp(iso: string) {
  const formatted = new Intl.DateTimeFormat("en-GB", {
    timeZone,
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date(iso));
  return `${formatted} IST`;
}

export function formatDate(iso: string) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone,
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(new Date(iso));
}

export function formatDuration(ms: number) {
  const total = Math.max(0, Math.round(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${seconds.toString().padStart(2, "0")}s`;
  return `${seconds}s`;
}

export function formatPercent(numerator: number, denominator: number) {
  if (denominator <= 0) return "—";
  return `${Math.round((numerator / denominator) * 100)}%`;
}

export function formatCostEstimate(
  costEstimate: string | null | undefined,
  options?: { demoMode?: boolean; running?: boolean },
) {
  if (options?.running) return "—";
  if (options?.demoMode) return "$0.00";
  if (!costEstimate) return "—";
  const value = Number(costEstimate);
  if (!Number.isFinite(value)) return "—";
  if (value <= 0) return "$0.00";
  if (value < 0.0001) return "<$0.0001";
  if (value < 0.1) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(2)}`;
}

export const depthLabel = {
  survey: "Survey",
  standard: "Standard",
  deep: "Deep",
} as const;

export const sourceLabel = {
  "open-web": "Open web",
  primary: "Primary literature",
  mixed: "Mixed sources",
} as const;

export const budgetLabel = {
  tight: "12 calls",
  standard: "30 calls",
  extended: "60 calls",
} as const;

export const modelOptions = [
  { value: "gpt-4o-mini", label: "gpt-4o-mini · Fast", note: "Lowest cost and fastest runs; simpler synthesis." },
  { value: "gpt-4.1-mini", label: "gpt-4.1-mini · Balanced", note: "Stronger instruction following at modest cost." },
  { value: "gpt-4o", label: "gpt-4o · Strong", note: "Higher planning and synthesis quality; higher cost and latency." },
  { value: "gpt-4.1", label: "gpt-4.1 · Best", note: "Strongest multi-source synthesis and outlines; highest cost and latency." },
] as const;

export function formatConfig(config: {
  depth: keyof typeof depthLabel;
  sources: keyof typeof sourceLabel;
  budget: keyof typeof budgetLabel;
  model?: string;
}) {
  const parts: string[] = [depthLabel[config.depth], sourceLabel[config.sources], budgetLabel[config.budget]];
  if (config.model) parts.push(config.model);
  return parts.join(" · ");
}

export function parseDomainInput(raw: string): string[] {
  const seen = new Set<string>();
  const domains: string[] = [];
  for (const part of raw.split(/[\s,]+/)) {
    let token = part.trim().toLowerCase();
    if (!token) continue;
    if (token.includes("://")) {
      try {
        token = new URL(token).hostname.toLowerCase();
      } catch {
        /* Keep token so backend validation reports invalid hostnames. */
      }
    } else {
      token = token.split("/")[0]?.split(":")[0] ?? "";
    }
    token = token.replace(/^\.+|\.+$/g, "");
    if (!token || seen.has(token)) continue;
    seen.add(token);
    domains.push(token);
  }
  return domains;
}

export const runStatusLabel = {
  queued: "Queued",
  running: "Running",
  paused: "Paused",
  awaiting_review: "Awaiting review",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
} as const;

export const nodeStatusLabel = {
  queued: "Queued",
  ready: "Ready",
  running: "Running",
  completed: "Completed",
  retry: "Retry",
  failed: "Failed",
  waiting_approval: "Waiting for approval",
} as const;

export const nodeKindLabel = {
  supervisor: "Supervisor",
  research: "Research task",
  critic: "Evidence critic",
  synthesis: "Synthesis",
} as const;
