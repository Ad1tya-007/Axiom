import type { ActivityEvent, Graph, GraphNode, Run } from "./types";

function parsedTime(iso: string | null | undefined): number {
  if (!iso) return Number.NaN;
  return Date.parse(iso);
}

export function isStaleRunUpdate(cached: Run | undefined, incoming: Run): boolean {
  if (!cached) return false;
  const cachedUpdated = parsedTime(cached.updatedAt);
  const incomingUpdated = parsedTime(incoming.updatedAt);
  return (
    Number.isFinite(cachedUpdated) &&
    Number.isFinite(incomingUpdated) &&
    cachedUpdated > incomingUpdated
  );
}

/**
 * Merge summary rows from `GET /api/runs` into the client cache without
 * discarding detail-only fields (`approval`, `collected`) or evicting a run
 * that was loaded directly via `GET /api/runs/{id}`.
 */
export function mergeListedRuns(existing: Run[], listed: Run[]): Run[] {
  const byId = new Map(existing.map((run) => [run.id, run]));
  const seen = new Set<string>();
  const merged: Run[] = [];

  for (const item of listed) {
    seen.add(item.id);
    const cached = byId.get(item.id);
    if (!cached) {
      merged.push(item);
      continue;
    }
    if (isStaleRunUpdate(cached, item)) {
      merged.push(cached);
      continue;
    }
    const cachedUpdated = parsedTime(cached.updatedAt);
    const itemUpdated = parsedTime(item.updatedAt);
    const sameStage =
      cached.status === item.status && cached.backendStatus === item.backendStatus;
    const isNewerSnapshot =
      Number.isFinite(cachedUpdated) &&
      Number.isFinite(itemUpdated) &&
      itemUpdated > cachedUpdated;
    const preserveDetails =
      sameStage && !isNewerSnapshot && cached.sourceCount === item.sourceCount;
    merged.push({
      ...cached,
      ...item,
      approval: item.approval ?? (preserveDetails ? cached.approval : undefined),
      collected: item.collected ?? (preserveDetails ? cached.collected : undefined),
      parentRun: item.parentRun ?? cached.parentRun,
      followUps: item.followUps ?? cached.followUps,
      followUpContext: item.followUpContext ?? cached.followUpContext,
    });
  }

  for (const cached of existing) {
    if (!seen.has(cached.id)) {
      merged.push(cached);
    }
  }

  return merged;
}

export function upsertRun(existing: Run[], run: Run): Run[] {
  const index = existing.findIndex((item) => item.id === run.id);
  if (index === -1) return [run, ...existing];
  const next = existing.slice();
  next[index] = run;
  return next;
}

function sequenceOf(id: string): number | null {
  if (!/^\d+$/.test(id)) return null;
  const parsed = Number(id);
  return Number.isSafeInteger(parsed) ? parsed : null;
}

export function lastActivitySequence(events: ActivityEvent[]): number {
  let max = 0;
  for (const event of events) {
    const seq = sequenceOf(event.id);
    if (seq !== null && seq > max) max = seq;
  }
  return max;
}

export function mergeActivityEvents(
  current: ActivityEvent[],
  incoming: ActivityEvent,
): ActivityEvent[] {
  if (current.some((item) => item.id === incoming.id)) return current;
  const next = [...current, incoming];
  const incomingSeq = sequenceOf(incoming.id);
  if (incomingSeq === null) return next;
  const prev = current[current.length - 1];
  const prevSeq = prev ? sequenceOf(prev.id) : null;
  if (prevSeq === null || incomingSeq > prevSeq) return next;
  next.sort((a, b) => {
    const aSeq = sequenceOf(a.id);
    const bSeq = sequenceOf(b.id);
    if (aSeq !== null && bSeq !== null) return aSeq - bSeq;
    return 0;
  });
  return next;
}

export function applyActivityToGraph(
  graph: Graph,
  event: ActivityEvent,
  run?: Run,
): Graph {
  if (!event.taskId) return graph;
  const target = graph.nodes.find((node) => node.id === event.taskId);
  if (!target) return graph;

  const nextState: GraphNode["state"] = event.message.endsWith("finished.")
    ? "completed"
    : event.message.includes("tool error")
      ? "failed"
      : "running";

  if (target.state === "waiting_approval" && run?.status === "awaiting_review") {
    return graph;
  }
  if (target.state === "completed" && nextState !== "completed") {
    return graph;
  }
  if (target.state === nextState) {
    return graph;
  }

  return {
    ...graph,
    nodes: graph.nodes.map((node) =>
      node.id === event.taskId ? { ...node, state: nextState } : node,
    ),
  };
}

export function preferredNode(nodes: GraphNode[]): string | null {
  return (
    nodes.find((node) => node.state === "running") ??
    nodes.find((node) => node.state === "waiting_approval") ??
    nodes.find((node) => node.state === "failed") ??
    nodes.find((node) => node.state === "retry") ??
    nodes[0]
  )?.id ?? null;
}

export function resolveSelectedNodeId(
  nodes: GraphNode[],
  picked: { runId: string; id: string | null } | null,
  runId: string,
  requestedNodeId: string | null,
): string | null {
  if (picked && picked.runId === runId) {
    if (picked.id === null || nodes.some((node) => node.id === picked.id)) {
      return picked.id;
    }
  }
  if (requestedNodeId && nodes.some((node) => node.id === requestedNodeId)) {
    return requestedNodeId;
  }
  return preferredNode(nodes);
}
