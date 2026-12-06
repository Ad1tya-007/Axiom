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

export function formatConfig(config: {
  depth: keyof typeof depthLabel;
  sources: keyof typeof sourceLabel;
  budget: keyof typeof budgetLabel;
}) {
  return `${depthLabel[config.depth]} · ${sourceLabel[config.sources]} · ${budgetLabel[config.budget]}`;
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
