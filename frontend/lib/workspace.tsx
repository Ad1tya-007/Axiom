"use client";

import { createContext, useContext, useEffect, useMemo, useSyncExternalStore, type ReactNode } from "react";
import {
  ApiError,
  approveRun,
  createRun,
  downloadEvaluationsExport,
  getEvaluations,
  getGraph,
  getHealth,
  getReport,
  getRun,
  listRuns,
  postControl,
  reviseRun,
  runEvaluations,
} from "@/lib/api";
import { subscribeRunEvents } from "@/lib/sse";
import type {
  ActivityEvent,
  ApprovalDecision,
  EvaluationFixture,
  EvaluationRunRequest,
  EvaluationRunResponse,
  EvaluationScope,
  Graph,
  GraphNode,
  HealthStatus,
  Report,
  Run,
  RunConfig,
  RunStatus,
} from "@/lib/types";

type Cache = {
  runs: Run[];
  graphs: Record<string, Graph>;
  reports: Record<string, Report>;
  activity: Record<string, ActivityEvent[]>;
  missing: Record<string, true>;
  disconnected: Record<string, true>;
  evaluations: EvaluationFixture | null;
  evaluationScope: EvaluationScope;
  health: HealthStatus | null;
  decisions: Record<string, ApprovalDecision>;
  notice: string;
  loadError: string;
};

type Workspace = {
  runs: Run[];
  evaluations: EvaluationFixture;
  evaluationScope: EvaluationScope;
  health: HealthStatus | null;
  notice: string;
  loadError: string;
  getRun: (id: string) => Run | undefined;
  getGraph: (id: string) => Graph | undefined;
  getActivity: (id: string) => ActivityEvent[];
  getReport: (id: string) => Report | undefined;
  isMissing: (id: string) => boolean;
  isDisconnected: (id: string) => boolean;
  approvalFor: (id: string) => ApprovalDecision | undefined;
  watchRun: (id: string) => () => void;
  startRun: (input: { question: string; config: RunConfig }) => Promise<Run>;
  recordApproval: (id: string, decision: ApprovalDecision["decision"], note: string) => Promise<void>;
  previewControl: (id: string, status: RunStatus, note?: string) => Promise<void>;
  setEvaluationScope: (scope: EvaluationScope) => Promise<void>;
  refreshEvaluations: (scope?: EvaluationScope) => Promise<void>;
  runBenchmarks: (input: EvaluationRunRequest) => Promise<EvaluationRunResponse>;
  exportEvaluations: (scope?: EvaluationScope) => Promise<void>;
  announce: (message: string) => void;
};

const emptyEvaluations: EvaluationFixture = {
  suiteVersion: "",
  scope: "all",
  historyKind: "suites",
  metrics: [],
  history: [],
  recovery: [],
  efficiency: [],
  benchmarks: [],
  userRuns: [],
  activeRuns: [],
  counts: {
    benchmarksScored: 0,
    benchmarksActive: 0,
    benchmarksTotal: 20,
    userRunsScored: 0,
    userRunsActive: 0,
  },
};

const listeners = new Set<() => void>();
let cache: Cache = {
  runs: [],
  graphs: {},
  reports: {},
  activity: {},
  missing: {},
  disconnected: {},
  evaluations: null,
  evaluationScope: "all",
  health: null,
  decisions: {},
  notice: "",
  loadError: "",
};
const elapsedSeeds = new Map<string, number>();

function emit() {
  listeners.forEach((listener) => listener());
}

function update(patch: Partial<Cache>) {
  cache = { ...cache, ...patch };
  emit();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function readCache() {
  return cache;
}

function withClock(run: Run): Run {
  if (run.status !== "running" || !run.startedAt) return { ...run, liveElapsedMs: undefined };
  const key = `${run.id}:${run.startedAt}`;
  if (!elapsedSeeds.has(key)) elapsedSeeds.set(key, Date.now() - Date.parse(run.startedAt));
  return { ...run, liveElapsedMs: elapsedSeeds.get(key), durationMs: null };
}

function rememberRun(run: Run) {
  const missing = { ...cache.missing };
  delete missing[run.id];
  const runs = [withClock(run), ...cache.runs.filter((item) => item.id !== run.id)];
  update({ runs, missing });
}

function patchNode(runId: string, event: ActivityEvent) {
  if (!event.taskId) return;
  const graph = cache.graphs[runId];
  if (!graph) return;
  const state: GraphNode["state"] = event.message.endsWith("finished.")
    ? "completed"
    : event.message.includes("tool error")
      ? "failed"
      : "running";
  update({
    graphs: {
      ...cache.graphs,
      [runId]: {
        ...graph,
        nodes: graph.nodes.map((node) => (node.id === event.taskId ? { ...node, state } : node)),
      },
    },
  });
}

async function refreshRun(id: string) {
  try {
    const [run, graph] = await Promise.all([getRun(id), getGraph(id)]);
    rememberRun(run);
    update({ graphs: { ...cache.graphs, [id]: graph } });
    if (run.hasReport && !cache.reports[id]) {
      try {
        const report = await getReport(id);
        update({ reports: { ...cache.reports, [id]: report } });
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 404) throw error;
      }
    }
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      update({ missing: { ...cache.missing, [id]: true } });
      return;
    }
    update({ loadError: error instanceof Error ? error.message : "The API is unreachable." });
  }
}

const actions = {
  watchRun(id: string) {
    void refreshRun(id);
    const timer = window.setInterval(() => {
      void refreshRun(id);
    }, 1500);
    const stopEvents = subscribeRunEvents(id, {
      onEvent: (event) => {
        const current = cache.activity[id] ?? [];
        if (current.some((item) => item.id === event.id)) return;
        update({ activity: { ...cache.activity, [id]: [...current, event] } });
        patchNode(id, event);
        void refreshRun(id);
      },
      onOpen: () => {
        const disconnected = { ...cache.disconnected };
        delete disconnected[id];
        update({ disconnected });
      },
      onDisconnect: () => update({ disconnected: { ...cache.disconnected, [id]: true } }),
    });
    return () => {
      window.clearInterval(timer);
      stopEvents();
    };
  },
  async startRun({ question, config }: { question: string; config: RunConfig }) {
    const run = await createRun(question, config);
    rememberRun(run);
    update({ notice: "" });
    return run;
  },
  async recordApproval(id: string, decision: ApprovalDecision["decision"], note: string) {
    const current = cache.runs.find((item) => item.id === id);
    const snapshotHash = current?.approval?.snapshotHash;
    try {
      const run =
        decision === "approved"
          ? await approveRun(id, note, snapshotHash)
          : await reviseRun(id, note);
      rememberRun(run);
      update({
        decisions: {
          ...cache.decisions,
          [id]: { decision, note, at: new Date().toISOString() },
        },
        notice: decision === "approved" ? "Approval sent." : "Revision sent.",
      });
      await refreshRun(id);
    } catch (error) {
      update({
        notice:
          error instanceof Error ? error.message : "That approval decision was rejected.",
      });
      await refreshRun(id);
    }
  },
  async previewControl(id: string, status: RunStatus, note?: string) {
    void note;
    const action = status === "paused" ? "pause" : status === "cancelled" ? "cancel" : "resume";
    try {
      const run = await postControl(id, action);
      rememberRun(run);
      await refreshRun(id);
    } catch (error) {
      update({ notice: error instanceof Error ? error.message : "That control was rejected." });
    }
  },
  async refreshEvaluations(scope?: EvaluationScope) {
    const target = scope ?? cache.evaluationScope;
    try {
      const evaluations = await getEvaluations(target);
      update({ evaluations, evaluationScope: target, loadError: "" });
    } catch (error) {
      update({ loadError: error instanceof Error ? error.message : "The API is unreachable." });
    }
  },
  async setEvaluationScope(scope: EvaluationScope) {
    update({ evaluationScope: scope });
    await actions.refreshEvaluations(scope);
  },
  async runBenchmarks(input: EvaluationRunRequest) {
    const response = await runEvaluations({ autoApprove: true, ...input });
    const count = Object.keys(response.runIds).length;
    const modeLabel = response.mode === "demo" ? "simulated" : "live";
    update({
      notice: `Started ${count} ${modeLabel} benchmark ${count === 1 ? "run" : "runs"}.`,
    });
    const [listed, evaluations] = await Promise.all([
      listRuns(),
      getEvaluations(cache.evaluationScope),
    ]);
    update({ runs: listed.runs.map(withClock), evaluations, loadError: "" });
    return response;
  },
  async exportEvaluations(scope?: EvaluationScope) {
    const target = scope ?? cache.evaluationScope;
    try {
      await downloadEvaluationsExport(target);
      update({ notice: "Exported evaluation results." });
    } catch (error) {
      update({ notice: error instanceof Error ? error.message : "Export failed." });
    }
  },
  announce(message: string) {
    update({ notice: message });
  },
};

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const snapshot = useSyncExternalStore(subscribe, readCache, readCache);

  useEffect(() => {
    let stop = false;
    void (async () => {
      try {
        const [health, listed, evaluations] = await Promise.all([
          getHealth(),
          listRuns(),
          getEvaluations(cache.evaluationScope),
        ]);
        if (stop) return;
        update({
          health,
          runs: listed.runs.map(withClock),
          evaluations,
          loadError: "",
        });
      } catch (error) {
        if (!stop) update({ loadError: error instanceof Error ? error.message : "The API is unreachable." });
      }
    })();
    return () => {
      stop = true;
    };
  }, []);

  const value = useMemo<Workspace>(() => {
    const evaluations = snapshot.evaluations ?? emptyEvaluations;
    return {
      ...actions,
      runs: snapshot.runs.map(withClock),
      evaluations,
      evaluationScope: snapshot.evaluationScope,
      health: snapshot.health,
      notice: snapshot.notice,
      loadError: snapshot.loadError,
      getRun: (id) => snapshot.runs.find((run) => run.id === id),
      getGraph: (id) => snapshot.graphs[id],
      getActivity: (id) => snapshot.activity[id] ?? [],
      getReport: (id) => snapshot.reports[id],
      isMissing: (id) => Boolean(snapshot.missing[id]),
      isDisconnected: (id) => Boolean(snapshot.disconnected[id]),
      approvalFor: (id) => snapshot.decisions[id],
    };
  }, [snapshot]);

  useEffect(() => {
    if (!snapshot.notice) return;
    const timeout = window.setTimeout(() => update({ notice: "" }), 2400);
    return () => window.clearTimeout(timeout);
  }, [snapshot.notice]);

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

const WorkspaceContext = createContext<Workspace | null>(null);

export function useWorkspace() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return workspace;
}
