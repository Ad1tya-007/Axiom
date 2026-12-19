"use client";

import { createContext, useContext, useEffect, useMemo, useSyncExternalStore, type ReactNode } from "react";
import {
  ApiError,
  approvePlan,
  approveRun,
  createRun,
  downloadEvaluationsExport,
  getEvaluations,
  getGraph,
  getHealth,
  getReport,
  getRun,
  getTrace,
  listRuns,
  postControl,
  replanRun,
  reviseRun,
  runEvaluations,
} from "@/lib/api";
import { subscribeRunEvents } from "@/lib/sse";
import {
  applyActivityToGraph,
  isStaleRunUpdate,
  lastActivitySequence,
  mergeActivityEvents,
  mergeListedRuns,
  upsertRun,
} from "@/lib/workspace-state";
import type {
  ActivityEvent,
  ApprovalDecision,
  ApprovalDecisionOptions,
  ApprovePlanInput,
  EvaluationFixture,
  EvaluationRunRequest,
  EvaluationRunResponse,
  EvaluationScope,
  Graph,
  HealthStatus,
  Report,
  Run,
  RunConfig,
  RunStatus,
  RunTrace,
} from "@/lib/types";

type Cache = {
  runs: Run[];
  graphs: Record<string, Graph>;
  reports: Record<string, Report>;
  traces: Record<string, RunTrace>;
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
  getTrace: (id: string) => RunTrace | undefined;
  getActivity: (id: string) => ActivityEvent[];
  getReport: (id: string) => Report | undefined;
  isMissing: (id: string) => boolean;
  isDisconnected: (id: string) => boolean;
  approvalFor: (id: string) => ApprovalDecision | undefined;
  watchRun: (id: string) => () => void;
  startRun: (input: { question: string; config: RunConfig }) => Promise<Run>;
  recordApproval: (
    id: string,
    decision: ApprovalDecision["decision"],
    note: string,
    options?: ApprovalDecisionOptions,
  ) => Promise<void>;
  approvePlanRun: (id: string, input: Omit<ApprovePlanInput, "planSnapshotHash">) => Promise<boolean>;
  replanRunRequest: (id: string, note: string) => Promise<boolean>;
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
  traces: {},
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
const refreshInFlight = new Map<string, Promise<void>>();
const refreshQueued = new Map<string, Promise<void>>();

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
  const runs = upsertRun(cache.runs, withClock(run));
  update({ runs, missing });
}

function patchNode(runId: string, event: ActivityEvent) {
  const graph = cache.graphs[runId];
  if (!graph) return;
  const run = cache.runs.find((item) => item.id === runId);
  const next = applyActivityToGraph(graph, event, run);
  if (next === graph) return;
  update({
    graphs: {
      ...cache.graphs,
      [runId]: next,
    },
  });
}

async function runRefresh(id: string) {
  try {
    const [run, graph, trace] = await Promise.all([
      getRun(id),
      getGraph(id),
      getTrace(id).catch(() => null),
    ]);
    const cached = cache.runs.find((item) => item.id === run.id);
    if (isStaleRunUpdate(cached, run)) {
      return;
    }
    const missing = { ...cache.missing };
    delete missing[run.id];
    const runs = upsertRun(cache.runs, withClock(run));
    update({
      runs,
      missing,
      graphs: { ...cache.graphs, [id]: graph },
      ...(trace ? { traces: { ...cache.traces, [id]: trace } } : {}),
      loadError: "",
    });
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

function refreshRun(id: string): Promise<void> {
  const active = refreshInFlight.get(id);
  if (active) {
    const queued = refreshQueued.get(id);
    if (queued) return queued;
    const next = active.then(() => {
      refreshQueued.delete(id);
      return refreshRun(id);
    });
    refreshQueued.set(id, next);
    return next;
  }
  const promise = runRefresh(id).finally(() => {
    refreshInFlight.delete(id);
  });
  refreshInFlight.set(id, promise);
  return promise;
}

const actions = {
  watchRun(id: string) {
    void refreshRun(id);
    let eventRefreshTimer: number | null = null;
    const scheduleEventRefresh = () => {
      if (eventRefreshTimer !== null) return;
      eventRefreshTimer = window.setTimeout(() => {
        eventRefreshTimer = null;
        void refreshRun(id);
      }, 50);
    };
    const timer = window.setInterval(() => {
      void refreshRun(id);
    }, 1500);
    const existingEvents = cache.activity[id] ?? [];
    const stopEvents = subscribeRunEvents(
      id,
      {
        onEvent: (event) => {
          const current = cache.activity[id] ?? [];
          const next = mergeActivityEvents(current, event);
          if (next === current) return;
          update({ activity: { ...cache.activity, [id]: next } });
          patchNode(id, event);
          scheduleEventRefresh();
        },
        onOpen: () => {
          const disconnected = { ...cache.disconnected };
          delete disconnected[id];
          update({ disconnected });
        },
        onDisconnect: () => update({ disconnected: { ...cache.disconnected, [id]: true } }),
      },
      {
        after: lastActivitySequence(existingEvents),
        seenIds: existingEvents.map((item) => item.id),
      },
    );
    return () => {
      if (eventRefreshTimer !== null) {
        window.clearTimeout(eventRefreshTimer);
        eventRefreshTimer = null;
      }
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
  async recordApproval(
    id: string,
    decision: ApprovalDecision["decision"],
    note: string,
    options?: ApprovalDecisionOptions,
  ) {
    const current = cache.runs.find((item) => item.id === id);
    const snapshotHash = current?.approval?.snapshotHash;
    try {
      const run =
        decision === "approved"
          ? await approveRun(id, note, snapshotHash, {
              excludedSourceIds: options?.excludedSourceIds,
              excludedEvidenceIds: options?.excludedEvidenceIds,
            })
          : await reviseRun(id, note, {
              snapshotHash,
              targetTaskIds: options?.targetTaskIds,
            });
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
  async approvePlanRun(id: string, input: Omit<ApprovePlanInput, "planSnapshotHash">) {
    const current = cache.runs.find((item) => item.id === id);
    const planSnapshotHash = current?.approval?.planSnapshotHash;
    try {
      const payload: ApprovePlanInput = {
        ...input,
        ...(planSnapshotHash ? { planSnapshotHash } : {}),
      };
      const run = await approvePlan(id, payload);
      rememberRun(run);
      update({ notice: "Plan approved. Starting research." });
      await refreshRun(id);
      return true;
    } catch (error) {
      update({
        notice: error instanceof Error ? error.message : "Plan approval was rejected.",
      });
      await refreshRun(id);
      return false;
    }
  },
  async replanRunRequest(id: string, note: string) {
    const current = cache.runs.find((item) => item.id === id);
    const planSnapshotHash = current?.approval?.planSnapshotHash;
    try {
      const run = await replanRun(id, note, planSnapshotHash);
      rememberRun(run);
      update({ notice: "Re-plan requested." });
      await refreshRun(id);
      return true;
    } catch (error) {
      update({
        notice: error instanceof Error ? error.message : "Re-plan request was rejected.",
      });
      await refreshRun(id);
      return false;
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
    update({
      runs: mergeListedRuns(cache.runs, listed.runs).map(withClock),
      evaluations,
      loadError: "",
    });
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
          runs: mergeListedRuns(cache.runs, listed.runs).map(withClock),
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
      getTrace: (id) => snapshot.traces[id],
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
