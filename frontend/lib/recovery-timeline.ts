import type { Graph, GraphNode, NodeState, Run, RunTrace } from "./types";

export type RecoveryEventKind =
  | "task_started"
  | "task_finished"
  | "task_retry"
  | "tool_call"
  | "tool_blocked"
  | "tool_retry"
  | "gate_opened"
  | "gate_resolved";

export type RecoveryEvent = {
  id: string;
  at: string;
  kind: RecoveryEventKind;
  label: string;
  taskId?: string;
  recordedState?: NodeState;
};

export type RecoveryPlayback = {
  events: RecoveryEvent[];
  index: number;
  at: string | null;
  live: boolean;
  graph: Graph | null;
  note: string;
};

function timeValue(iso: string | null | undefined): number {
  if (!iso) return Number.NaN;
  return Date.parse(iso);
}

function nodeStateFromTaskStatus(status: string): NodeState {
  const normalized = status.trim().toLowerCase();
  if (normalized === "completed" || normalized === "succeeded") return "completed";
  if (normalized === "failed") return "failed";
  if (normalized === "retry" || normalized === "retrying") return "retry";
  if (normalized === "waiting_approval" || normalized === "waiting") return "waiting_approval";
  if (normalized === "running") return "running";
  if (normalized === "ready") return "ready";
  return "queued";
}

export function buildRecoveryEvents(trace: RunTrace | undefined): RecoveryEvent[] {
  if (!trace) return [];
  const events: RecoveryEvent[] = [];

  for (const task of trace.tasks ?? []) {
    if (task.startedAt) {
      events.push({
        id: `${task.id}-started`,
        at: task.startedAt,
        kind: task.attempt > 1 ? "task_retry" : "task_started",
        label:
          task.attempt > 1
            ? `${task.title} retried (attempt ${task.attempt})`
            : `${task.title} started`,
        taskId: task.id,
        recordedState: task.attempt > 1 ? "retry" : "running",
      });
    }
    if (task.completedAt) {
      events.push({
        id: `${task.id}-finished`,
        at: task.completedAt,
        kind: "task_finished",
        label: `${task.title} ${task.status}`,
        taskId: task.id,
        recordedState: nodeStateFromTaskStatus(task.status),
      });
    }
  }

  for (const call of trace.toolCalls ?? []) {
    events.push({
      id: call.id,
      at: call.createdAt,
      kind: call.policyBlocked || call.status === "blocked" ? "tool_blocked" : call.retryCount > 0 ? "tool_retry" : "tool_call",
      label: call.policyBlocked
        ? `${call.toolName} blocked`
        : call.retryCount > 0
          ? `${call.toolName} repeated`
          : `${call.toolName} ${call.status}`,
      taskId: call.taskId,
    });
  }

  for (const approval of trace.approvals ?? []) {
    events.push({
      id: `${approval.id}-opened`,
      at: approval.createdAt,
      kind: "gate_opened",
      label: `${approval.gate} gate opened`,
    });
    if (approval.resolvedAt) {
      events.push({
        id: `${approval.id}-resolved`,
        at: approval.resolvedAt,
        kind: "gate_resolved",
        label: `${approval.gate} gate ${approval.status}`,
      });
    }
  }

  return events
    .filter((event) => Number.isFinite(timeValue(event.at)))
    .sort((a, b) => timeValue(a.at) - timeValue(b.at) || a.id.localeCompare(b.id));
}

export function replayGraphAt(
  graph: Graph | null | undefined,
  trace: RunTrace | undefined,
  at: string | null,
): Graph | null {
  if (!graph) return null;
  if (!trace || !at) return graph;
  const cutoff = timeValue(at);
  if (!Number.isFinite(cutoff)) return graph;
  const tasks = new Map((trace.tasks ?? []).map((task) => [task.id, task]));

  return {
    ...graph,
    nodes: graph.nodes.map((node) => {
      const task = tasks.get(node.id);
      if (!task) {
        return { ...node, state: "queued" as const };
      }
      const started = timeValue(task.startedAt);
      const finished = timeValue(task.completedAt);
      let state: NodeState = "queued";
      if (Number.isFinite(started) && started <= cutoff) {
        state = task.attempt > 1 ? "retry" : "running";
      }
      if (Number.isFinite(finished) && finished <= cutoff) {
        state = nodeStateFromTaskStatus(task.status);
      }
      return { ...node, state };
    }),
  };
}

export function deriveRecoveryPlayback(input: {
  run: Run;
  graph: Graph | null | undefined;
  trace: RunTrace | undefined;
  index: number | null;
}): RecoveryPlayback {
  const events = buildRecoveryEvents(input.trace);
  const live = input.run.status === "running" || input.run.status === "queued" || input.run.status === "awaiting_review";
  const lastIndex = Math.max(0, events.length - 1);
  const index = input.index == null ? lastIndex : Math.min(Math.max(0, input.index), lastIndex);
  const at = events[index]?.at ?? null;
  const scrubbing = input.index != null && events.length > 0 && index < lastIndex;
  const graph = scrubbing ? replayGraphAt(input.graph, input.trace, at) : input.graph ?? null;

  let note = "Playback stays on recorded task, tool, and approval events.";
  if (events.length === 0) {
    note = "No recorded timeline events are stored for this run yet.";
  } else if (live && scrubbing) {
    note = "Playback is paused on a recorded event. The live run is still in progress and is not shown as finished.";
  } else if (live) {
    note = "This run is still live. The timeline shows recorded events only.";
  }

  return { events, index, at, live, graph, note };
}

export function survivingWorkLabel(trace: RunTrace | undefined): string {
  const completed = (trace?.tasks ?? []).filter((task) => task.completedAt && task.status === "completed");
  if (completed.length === 0) return "No completed task is recorded yet.";
  return `${completed.length} completed ${completed.length === 1 ? "task" : "tasks"} survived in the stored trace.`;
}
