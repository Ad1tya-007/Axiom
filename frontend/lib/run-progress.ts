import type { EffectiveRunStatus } from "./run-notifications";
import type { Graph, GraphNode, Run, RunConfig } from "./types";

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

function resolveProgressStatus(run: ProgressRun): EffectiveRunStatus {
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

export const INVESTIGATION_STAGES = [
  { id: "plan", label: "Plan" },
  { id: "approve_plan", label: "Approve plan" },
  { id: "research", label: "Research" },
  { id: "evidence_gate", label: "Evidence gate" },
  { id: "synthesize", label: "Synthesize" },
] as const;

export type InvestigationStageId = (typeof INVESTIGATION_STAGES)[number]["id"];

export type InvestigationStageState =
  | "complete"
  | "current"
  | "waiting"
  | "paused"
  | "failed"
  | "cancelled";

export type InvestigationStage = {
  id: InvestigationStageId;
  label: string;
  state: InvestigationStageState;
};

export type NextHumanActionKind =
  | "approve_plan"
  | "review_evidence"
  | "open_report"
  | "resume";

export type NextHumanAction = {
  kind: NextHumanActionKind;
  label: string;
  href?: string;
};

export type InvestigationProgress = {
  stages: InvestigationStage[];
  currentStageId: InvestigationStageId;
  currentStageLabel: string;
  activeTaskTitle: string;
  remainingToolBudget: number | null;
  toolCalls: number | null;
  toolCallCap: number | null;
  nextAction: NextHumanAction | null;
  waitingLabel: string;
};

type ProgressRun = Pick<
  Run,
  | "id"
  | "status"
  | "backendStatus"
  | "approval"
  | "phase"
  | "hasReport"
  | "config"
  | "metrics"
>;

const BUDGET_CAPS: Record<RunConfig["budget"], number> = {
  tight: 12,
  standard: 30,
  extended: 60,
};

const STAGE_INDEX: Record<InvestigationStageId, number> = {
  plan: 0,
  approve_plan: 1,
  research: 2,
  evidence_gate: 3,
  synthesize: 4,
};

function budgetCapFromConfig(budget: RunConfig["budget"] | undefined): number | null {
  if (!budget || !(budget in BUDGET_CAPS)) return null;
  return BUDGET_CAPS[budget];
}

function nodeByKind(graph: Graph | null | undefined, kind: GraphNode["kind"]): GraphNode | undefined {
  return graph?.nodes.find((node) => node.kind === kind);
}

function researchStarted(graph: Graph | null | undefined): boolean {
  return Boolean(
    graph?.nodes.some(
      (node) => node.kind === "research" && node.state !== "queued",
    ),
  );
}

export function inferInterruptedStage(
  run: ProgressRun,
  graph?: Graph | null,
): InvestigationStageId {
  const phase = (run.phase ?? "").toLowerCase();
  if (run.approval?.status === "pending") {
    if (run.approval.gate === "plan" || phase.includes("plan")) return "approve_plan";
    return "evidence_gate";
  }
  if (phase.includes("synth")) return "synthesize";
  if (phase.includes("plan") && phase.includes("approv")) return "approve_plan";
  if (phase.includes("await") && !phase.includes("plan")) return "evidence_gate";
  if (phase.includes("plan") && !researchStarted(graph)) return "plan";

  const synthesis = nodeByKind(graph, "synthesis");
  if (synthesis && synthesis.state !== "queued" && synthesis.state !== "ready") {
    return "synthesize";
  }
  const critic = nodeByKind(graph, "critic");
  if (critic?.state === "waiting_approval") return "evidence_gate";
  if (critic && critic.state !== "queued" && critic.state !== "ready") return "research";
  if (researchStarted(graph)) return "research";

  const supervisor = nodeByKind(graph, "supervisor");
  if (supervisor && supervisor.state !== "queued") return "plan";
  if (phase.includes("research") || phase.includes("paus") || phase.includes("fail")) {
    return "research";
  }
  return "research";
}

function currentStageForStatus(
  status: EffectiveRunStatus,
  run: ProgressRun,
  graph?: Graph | null,
): InvestigationStageId | "done" {
  switch (status) {
    case "CREATED":
    case "PLANNING":
      return "plan";
    case "WAITING_PLAN_APPROVAL":
      return "approve_plan";
    case "RUNNING":
      return "research";
    case "WAITING_APPROVAL":
      return "evidence_gate";
    case "SYNTHESIZING":
      return "synthesize";
    case "COMPLETED":
      return "done";
    case "PAUSED":
    case "FAILED":
    case "CANCELLED":
      return inferInterruptedStage(run, graph);
    default:
      return "research";
  }
}

function stageState(
  stageId: InvestigationStageId,
  current: InvestigationStageId | "done",
  status: EffectiveRunStatus,
): InvestigationStageState {
  if (current === "done") return "complete";
  const stageIndex = STAGE_INDEX[stageId];
  const currentIndex = STAGE_INDEX[current];
  if (stageIndex < currentIndex) return "complete";
  if (stageIndex > currentIndex) return "waiting";
  if (status === "PAUSED") return "paused";
  if (status === "FAILED") return "failed";
  if (status === "CANCELLED") return "cancelled";
  return "current";
}

function skipPlanApproval(run: ProgressRun, current: InvestigationStageId | "done"): boolean {
  if (run.config.requirePlanApproval === true) return false;
  if (current === "approve_plan") return false;
  if (current === "plan") return false;
  return run.config.requirePlanApproval === false || current === "done" || STAGE_INDEX[current] > 1;
}

export function activeTaskTitle(
  run: ProgressRun,
  graph: Graph | null | undefined,
  currentStageId: InvestigationStageId,
  status: EffectiveRunStatus,
): string {
  if (status === "COMPLETED") {
    return run.hasReport ? "Report ready" : "Synthesis complete";
  }
  if (status === "CANCELLED") return "Run cancelled";

  const nodes = graph?.nodes ?? [];
  const live = nodes.find((node) => node.state === "running" || node.state === "retry");
  if (live) return live.title;
  const waiting = nodes.find((node) => node.state === "waiting_approval");
  if (waiting) return waiting.title;
  const failed = nodes.find((node) => node.state === "failed");
  if (status === "FAILED" && failed) return failed.title;
  const ready = nodes.find((node) => node.state === "ready");
  if (ready && (status === "RUNNING" || status === "PLANNING" || status === "SYNTHESIZING")) {
    return ready.title;
  }

  const phase = (run.phase ?? "").trim();
  if (phase) return phase;
  return INVESTIGATION_STAGES.find((stage) => stage.id === currentStageId)?.label ?? "Investigation";
}

export function remainingToolBudget(run: ProgressRun): {
  remaining: number | null;
  used: number | null;
  cap: number | null;
} {
  const cap = run.metrics?.toolCallCap ?? budgetCapFromConfig(run.config.budget);
  const used = run.metrics?.toolCalls ?? (cap != null ? 0 : null);
  if (cap == null || used == null) {
    return { remaining: null, used, cap };
  }
  return { remaining: Math.max(0, cap - used), used, cap };
}

export function nextHumanAction(
  run: ProgressRun,
  status: EffectiveRunStatus,
): NextHumanAction | null {
  if (status === "WAITING_PLAN_APPROVAL") {
    return {
      kind: "approve_plan",
      label: "Approve plan",
      href: `/runs/${encodeURIComponent(run.id)}/review`,
    };
  }
  if (status === "WAITING_APPROVAL") {
    return {
      kind: "review_evidence",
      label: "Review evidence",
      href: `/runs/${encodeURIComponent(run.id)}/review`,
    };
  }
  if (status === "COMPLETED" && run.hasReport) {
    return {
      kind: "open_report",
      label: "Open report",
      href: `/runs/${encodeURIComponent(run.id)}/report`,
    };
  }
  if (status === "PAUSED" || status === "FAILED") {
    return { kind: "resume", label: "Resume" };
  }
  return null;
}

function waitingLabel(status: EffectiveRunStatus, currentStageLabel: string): string {
  switch (status) {
    case "CREATED":
    case "PLANNING":
      return "Planning in progress";
    case "RUNNING":
      return "Research in progress";
    case "SYNTHESIZING":
      return "Writing the report";
    case "WAITING_PLAN_APPROVAL":
      return "Waiting for plan approval";
    case "WAITING_APPROVAL":
      return "Waiting for evidence review";
    case "PAUSED":
      return `Paused during ${currentStageLabel}`;
    case "FAILED":
      return `Stopped during ${currentStageLabel}`;
    case "CANCELLED":
      return "Investigation cancelled";
    case "COMPLETED":
      return "Investigation complete";
    default:
      return currentStageLabel;
  }
}

export function deriveInvestigationProgress(
  run: ProgressRun,
  graph?: Graph | null,
): InvestigationProgress {
  const status = resolveProgressStatus(run);
  const current = currentStageForStatus(status, run, graph);
  const currentStageId = current === "done" ? "synthesize" : current;
  const skipApproval = skipPlanApproval(run, current);
  const stages: InvestigationStage[] = INVESTIGATION_STAGES.map((stage) => {
    let state = stageState(stage.id, current, status);
    if (stage.id === "approve_plan" && skipApproval && state !== "current") {
      state = "complete";
    }
    return { id: stage.id, label: stage.label, state };
  });
  const currentStageLabel =
    INVESTIGATION_STAGES.find((stage) => stage.id === currentStageId)?.label ?? "Investigation";
  const budget = remainingToolBudget(run);

  return {
    stages,
    currentStageId,
    currentStageLabel,
    activeTaskTitle: activeTaskTitle(run, graph, currentStageId, status),
    remainingToolBudget: budget.remaining,
    toolCalls: budget.used,
    toolCallCap: budget.cap,
    nextAction: nextHumanAction(run, status),
    waitingLabel: waitingLabel(status, currentStageLabel),
  };
}

export function formatRemainingBudget(progress: InvestigationProgress): string {
  if (progress.remainingToolBudget == null || progress.toolCallCap == null) {
    const budget = progress.toolCallCap;
    return budget != null ? `${budget} searches` : "Budget unavailable";
  }
  return `${progress.remainingToolBudget} of ${progress.toolCallCap} searches left`;
}
