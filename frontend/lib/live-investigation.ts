import type { CollectedDossier, CollectedFinding, Graph, GraphNode, Run } from "./types";

const BUDGET_CAPS = { tight: 12, standard: 30, extended: 60 } as const;

export type LiveFinding = CollectedFinding & {
  nodeState: GraphNode["state"] | null;
  stale: boolean;
};

export type LiveInvestigation = {
  live: boolean;
  gateOpen: boolean;
  currentTaskId: string | null;
  currentTaskTitle: string;
  remainingBudgetLabel: string;
  nextActionLabel: string;
  nextActionHref?: string;
  findings: LiveFinding[];
  currentFinding: LiveFinding | null;
  note: string;
};

function latestFindings(findings: CollectedFinding[]): CollectedFinding[] {
  const byTask = new Map<string, CollectedFinding>();
  for (const finding of findings) {
    byTask.set(finding.taskId, finding);
  }
  return Array.from(byTask.values());
}

function nodeForTask(graph: Graph | null | undefined, taskId: string): GraphNode | undefined {
  return graph?.nodes.find((node) => node.id === taskId);
}

export function isLiveInvestigation(run: Pick<Run, "status" | "backendStatus" | "phase">): boolean {
  if (run.status === "queued" || run.status === "running" || run.status === "awaiting_review") {
    return true;
  }
  const backend = run.backendStatus?.trim().toUpperCase();
  return backend === "PLANNING" || backend === "RUNNING" || backend === "SYNTHESIZING";
}

function remainingBudgetLabel(run: Run): string {
  const cap = run.metrics?.toolCallCap ?? BUDGET_CAPS[run.config.budget] ?? null;
  const used = run.metrics?.toolCalls ?? (cap != null ? 0 : null);
  if (cap == null || used == null) return "Search budget unavailable";
  return `${Math.max(0, cap - used)} of ${cap} searches left`;
}

function nextAction(run: Run): { label: string; href?: string } {
  if (run.status === "awaiting_review") {
    const plan = run.approval?.gate === "plan" || (run.phase ?? "").toLowerCase().includes("plan");
    return {
      label: plan ? "Approve plan" : "Review evidence",
      href: `/runs/${encodeURIComponent(run.id)}/review`,
    };
  }
  if (run.status === "completed" && run.hasReport) {
    return { label: "Open report", href: `/runs/${encodeURIComponent(run.id)}/report` };
  }
  if (run.status === "paused" || run.status === "failed") {
    return { label: "Resume" };
  }
  return { label: "No action needed" };
}

export function deriveLiveInvestigation(input: {
  run: Run;
  graph: Graph | null | undefined;
  pinnedTaskId?: string | null;
}): LiveInvestigation {
  const action = nextAction(input.run);
  const gateOpen = input.run.status === "awaiting_review";
  const live = isLiveInvestigation(input.run);
  const nodes = input.graph?.nodes ?? [];
  const running = nodes.find((node) => node.state === "running" || node.state === "retry");
  const pinned = input.pinnedTaskId
    ? nodes.find((node) => node.id === input.pinnedTaskId)
    : undefined;
  const current = pinned ?? running ?? nodes.find((node) => node.state === "waiting_approval") ?? null;

  const collected: CollectedDossier | undefined = input.run.collected ?? input.run.approval?.collected;
  const findings = latestFindings(collected?.findings ?? []).map((finding) => {
    const node = nodeForTask(input.graph, finding.taskId);
    const nodeState = node?.state ?? null;
    const retrying = nodeState === "retry" || nodeState === "running";
    const stale = gateOpen
      ? false
      : retrying || (finding.status !== "completed" && finding.status !== "failed");
    return { ...finding, nodeState, stale };
  });

  const currentFinding = gateOpen
    ? null
    : findings.find((finding) => finding.taskId === current?.id && !finding.stale) ??
      [...findings].reverse().find((finding) => !finding.stale) ??
      null;

  let note = "Findings update as tasks finish. A retried task replaces its earlier finding.";
  if (gateOpen) {
    note =
      input.run.approval?.gate === "plan"
        ? "The plan gate is open. Live findings pause until you review the plan."
        : "The evidence gate is open. Collected findings are ready for review, not a live current finding.";
  } else if (!live) {
    note = "This investigation is no longer live. Open the operator console for the stored graph.";
  }

  return {
    live,
    gateOpen,
    currentTaskId: current?.id ?? null,
    currentTaskTitle: current?.title ?? input.run.phase ?? "Investigation",
    remainingBudgetLabel: remainingBudgetLabel(input.run),
    nextActionLabel: action.label,
    nextActionHref: action.href,
    findings,
    currentFinding,
    note,
  };
}
