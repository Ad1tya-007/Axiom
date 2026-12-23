"use client";

import { usePathname } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  ApiError,
  approvePlan,
  approveRun,
  createFollowUp,
  createProfile,
  createRun,
  deleteProfile,
  deleteRun,
  downloadEvaluationsExport,
  getEvaluations,
  getGraph,
  getHealth,
  getReport,
  getRun,
  getRunsSummary,
  getTrace,
  listProfiles,
  listRuns,
  postControl,
  replanRun,
  reviseRun,
  runEvaluations,
  updateProfile,
} from "@/lib/api";
import { onSessionCleared, useAuth } from "@/lib/auth";
import {
  hasActiveRuns,
  hasNonTerminalRuns,
  RunStatusTracker,
} from "@/lib/run-notifications";
import { subscribeRunEvents } from "@/lib/sse";
import { toastStore } from "@/lib/toast-store";
import {
  getPendingReviewRuns,
  resolvePendingReviewCount,
} from "@/lib/workspace-inbox";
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
  GuardrailProfile,
  GuardrailProfileCreateInput,
  GuardrailProfileUpdateInput,
  HealthStatus,
  Report,
  Run,
  RunConfig,
  RunsSummary,
  RunStatus,
  RunTrace,
} from "@/lib/types";

type Cache = {
  ownerId: string | null;
  runs: Run[];
  runsMineOnly: boolean;
  profiles: GuardrailProfile[];
  profilesLoaded: boolean;
  runsNextCursor: string | null;
  hasPaginatedRuns: boolean;
  loadingMoreRuns: boolean;
  runsSummary: RunsSummary | null;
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
  runsMineOnly: boolean;
  profiles: GuardrailProfile[];
  profilesLoaded: boolean;
  runsSummary: RunsSummary | null;
  pendingReviewRuns: Run[];
  pendingReviewCount: number;
  hasMoreRuns: boolean;
  loadingMoreRuns: boolean;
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
  startRun: (input: {
    question: string;
    config: RunConfig;
    parentRunId?: string;
    includeParentSources?: boolean;
  }) => Promise<Run>;
  startFollowUp: (
    parentRunId: string,
    input: { question: string; config?: RunConfig; includeParentSources?: boolean },
  ) => Promise<Run>;
  loadRun: (id: string) => Promise<Run | undefined>;
  refreshProfiles: () => Promise<void>;
  saveGuardrailProfile: (input: GuardrailProfileCreateInput) => Promise<GuardrailProfile>;
  editGuardrailProfile: (
    id: string,
    input: GuardrailProfileUpdateInput,
  ) => Promise<GuardrailProfile>;
  removeGuardrailProfile: (id: string) => Promise<void>;
  loadMoreRuns: () => Promise<void>;
  searchRuns: (options?: {
    limit?: number;
    cursor?: string | null;
    q?: string;
    status?: string;
    model?: string;
    mine?: boolean;
    signal?: AbortSignal;
  }) => Promise<{ runs: Run[]; nextCursor: string | null }>;
  deleteRunById: (id: string) => Promise<boolean>;
  setRunsMineOnly: (mine: boolean) => Promise<void>;
  recordApproval: (
    id: string,
    decision: ApprovalDecision["decision"],
    note: string,
    options?: ApprovalDecisionOptions,
  ) => Promise<void>;
  approvePlanRun: (
    id: string,
    input: Omit<ApprovePlanInput, "planSnapshotHash">,
  ) => Promise<boolean>;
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

function createEmptyCache(ownerId: string | null = null): Cache {
  return {
    ownerId,
    runs: [],
    runsMineOnly: false,
    profiles: [],
    profilesLoaded: false,
    runsNextCursor: null,
    hasPaginatedRuns: false,
    loadingMoreRuns: false,
    runsSummary: null,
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
}

const BACKGROUND_POLL_INTERVAL_MS = 4500;
const FOCUS_REFRESH_COOLDOWN_MS = 1000;

const listeners = new Set<() => void>();
let cache: Cache = createEmptyCache(null);
const elapsedSeeds = new Map<string, number>();
const refreshInFlight = new Map<string, Promise<void>>();
const refreshQueued = new Map<string, Promise<void>>();
const runStatusTracker = new RunStatusTracker();
let activeSessionEpoch = 0;
let activePathname = "";
let listPollInFlight: Promise<void> | null = null;
let lastListPollAtMs = 0;

function emit() {
  listeners.forEach((listener) => listener());
}

function update(patch: Partial<Cache>) {
  cache = { ...cache, ...patch };
  emit();
}

function currentPathname(): string {
  if (typeof window !== "undefined") return window.location.pathname;
  return activePathname;
}

function emitRunTransitions(runs: readonly Run[]) {
  if (!runStatusTracker.isHydrated()) {
    for (const run of runs) {
      runStatusTracker.recordSilent(run);
    }
    return;
  }
  const { notifications, resolvedRunIds } = runStatusTracker.observe(runs, {
    pathname: currentPathname(),
    ownerId: cache.ownerId,
  });
  for (const runId of resolvedRunIds) {
    toastStore.dismissByRun(runId, {
      onlyStatuses: ["WAITING_PLAN_APPROVAL", "WAITING_APPROVAL"],
    });
  }
  for (const item of notifications) {
    toastStore.push({
      dedupeKey: item.dedupeKey,
      runId: item.runId,
      runStatus: item.status,
      kind: item.kind,
      title: item.title,
      description: item.description,
      meta: item.meta,
      durationMs: item.durationMs,
      action: {
        label: item.actionLabel,
        href: item.actionHref,
      },
    });
  }
}

export function resetWorkspaceCache(nextOwnerId: string | null = null) {
  activeSessionEpoch += 1;
  elapsedSeeds.clear();
  refreshInFlight.clear();
  refreshQueued.clear();
  listPollInFlight = null;
  lastListPollAtMs = 0;
  runStatusTracker.reset(nextOwnerId);
  toastStore.clear();
  cache = createEmptyCache(nextOwnerId);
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
  const epoch = activeSessionEpoch;
  try {
    const [run, graph, trace] = await Promise.all([
      getRun(id),
      getGraph(id),
      getTrace(id).catch(() => null),
    ]);
    if (epoch !== activeSessionEpoch) return;
    const cached = cache.runs.find((item) => item.id === run.id);
    if (isStaleRunUpdate(cached, run)) {
      return;
    }
    const missing = { ...cache.missing };
    delete missing[run.id];
    const clocked = withClock(run);
    const runs = upsertRun(cache.runs, clocked);
    emitRunTransitions([clocked]);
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
        if (epoch !== activeSessionEpoch) return;
        update({ reports: { ...cache.reports, [id]: report } });
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 404) throw error;
      }
    }
  } catch (error) {
    if (epoch !== activeSessionEpoch) return;
    if (error instanceof ApiError && error.status === 404) {
      update({ missing: { ...cache.missing, [id]: true } });
      return;
    }
    if (error instanceof ApiError && error.status === 401) {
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

async function refreshRunsSummary(mine: boolean = cache.runsMineOnly): Promise<void> {
  const epoch = activeSessionEpoch;
  try {
    const summary = await getRunsSummary({ mine });
    if (epoch !== activeSessionEpoch) return;
    update({ runsSummary: summary });
  } catch (error) {
    if (epoch !== activeSessionEpoch) return;
    if (error instanceof ApiError && error.status === 401) return;
  }
}

function pollRunsList(mine: boolean, options?: { minIntervalMs?: number }): Promise<void> {
  if (listPollInFlight) return listPollInFlight;
  const minInterval = options?.minIntervalMs ?? 0;
  if (minInterval > 0 && Date.now() - lastListPollAtMs < minInterval) {
    return Promise.resolve();
  }
  const epoch = activeSessionEpoch;
  lastListPollAtMs = Date.now();
  const promise = (async () => {
    try {
      const [listed, summary] = await Promise.all([
        listRuns({ mine }),
        getRunsSummary({ mine }).catch(() => null),
      ]);
      if (epoch !== activeSessionEpoch) return;
      const nextRuns = mergeListedRuns(cache.runs, listed.runs).map(withClock);
      emitRunTransitions(nextRuns);
      update({
        runs: nextRuns,
        ...(cache.hasPaginatedRuns ? {} : { runsNextCursor: listed.nextCursor }),
        ...(summary ? { runsSummary: summary } : {}),
        loadError: "",
      });
    } catch (error) {
      if (epoch !== activeSessionEpoch) return;
      if (error instanceof ApiError && error.status === 401) return;
    }
  })().finally(() => {
    if (listPollInFlight === promise) {
      listPollInFlight = null;
    }
  });
  listPollInFlight = promise;
  return promise;
}

const baseActions = {
  watchRun(id: string) {
    const epoch = activeSessionEpoch;
    void refreshRun(id);
    let eventRefreshTimer: number | null = null;
    const scheduleEventRefresh = () => {
      if (eventRefreshTimer !== null || epoch !== activeSessionEpoch) return;
      eventRefreshTimer = window.setTimeout(() => {
        eventRefreshTimer = null;
        if (epoch === activeSessionEpoch) void refreshRun(id);
      }, 50);
    };
    const timer = window.setInterval(() => {
      if (epoch === activeSessionEpoch) void refreshRun(id);
    }, 1500);
    const existingEvents = cache.activity[id] ?? [];
    const stopEvents = subscribeRunEvents(
      id,
      {
        onEvent: (event) => {
          if (epoch !== activeSessionEpoch) return;
          const current = cache.activity[id] ?? [];
          const next = mergeActivityEvents(current, event);
          if (next === current) return;
          update({ activity: { ...cache.activity, [id]: next } });
          patchNode(id, event);
          scheduleEventRefresh();
        },
        onOpen: () => {
          if (epoch !== activeSessionEpoch) return;
          const disconnected = { ...cache.disconnected };
          delete disconnected[id];
          update({ disconnected });
        },
        onDisconnect: () => {
          if (epoch !== activeSessionEpoch) return;
          update({ disconnected: { ...cache.disconnected, [id]: true } });
        },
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
  async startRun({
    question,
    config,
    parentRunId,
    includeParentSources,
  }: {
    question: string;
    config: RunConfig;
    parentRunId?: string;
    includeParentSources?: boolean;
  }) {
    const run = await createRun(question, config, { parentRunId, includeParentSources });
    rememberRun(run);
    runStatusTracker.recordSilent(run);
    update({ notice: "" });
    if (parentRunId) void refreshRun(parentRunId);
    void refreshRunsSummary(cache.runsMineOnly);
    return run;
  },
  async startFollowUp(
    parentRunId: string,
    input: { question: string; config?: RunConfig; includeParentSources?: boolean },
  ) {
    const run = await createFollowUp(parentRunId, input.question, {
      config: input.config,
      includeParentSources: input.includeParentSources,
    });
    rememberRun(run);
    runStatusTracker.recordSilent(run);
    update({ notice: "" });
    void refreshRun(parentRunId);
    void refreshRunsSummary(cache.runsMineOnly);
    return run;
  },
  async loadRun(id: string) {
    try {
      const run = await getRun(id);
      rememberRun(run);
      return run;
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        update({ missing: { ...cache.missing, [id]: true } });
        return undefined;
      }
      throw error;
    }
  },
  async refreshProfiles() {
    const epoch = activeSessionEpoch;
    try {
      const data = await listProfiles();
      if (epoch !== activeSessionEpoch) return;
      update({ profiles: data.profiles, profilesLoaded: true });
    } catch (error) {
      if (epoch !== activeSessionEpoch) return;
      if (error instanceof ApiError && error.status === 401) return;
    }
  },
  async saveGuardrailProfile(input: GuardrailProfileCreateInput) {
    const epoch = activeSessionEpoch;
    const created = await createProfile(input);
    if (epoch === activeSessionEpoch) {
      const next = [created, ...cache.profiles.filter((item) => item.id !== created.id)];
      update({ profiles: next, profilesLoaded: true });
    }
    return created;
  },
  async editGuardrailProfile(id: string, input: GuardrailProfileUpdateInput) {
    const epoch = activeSessionEpoch;
    const updated = await updateProfile(id, input);
    if (epoch === activeSessionEpoch) {
      const next = [updated, ...cache.profiles.filter((item) => item.id !== updated.id)];
      update({ profiles: next, profilesLoaded: true });
    }
    return updated;
  },
  async removeGuardrailProfile(id: string) {
    const epoch = activeSessionEpoch;
    await deleteProfile(id);
    if (epoch === activeSessionEpoch) {
      update({
        profiles: cache.profiles.filter((item) => item.id !== id),
        profilesLoaded: true,
      });
    }
  },
  async searchRuns(options?: {
    limit?: number;
    cursor?: string | null;
    q?: string;
    status?: string;
    model?: string;
    mine?: boolean;
    signal?: AbortSignal;
  }) {
    const mine = options?.mine ?? cache.runsMineOnly;
    return listRuns({
      limit: options?.limit,
      cursor: options?.cursor,
      q: options?.q,
      status: options?.status,
      model: options?.model,
      mine,
      signal: options?.signal,
    });
  },
  async loadMoreRuns() {
    const cursor = cache.runsNextCursor;
    if (!cursor || cache.loadingMoreRuns) return;
    const epoch = activeSessionEpoch;
    const mine = cache.runsMineOnly;
    update({ loadingMoreRuns: true });
    try {
      const listed = await listRuns({ mine, cursor });
      if (epoch !== activeSessionEpoch || mine !== cache.runsMineOnly) return;
      const existingIds = new Set(cache.runs.map((item) => item.id));
      const appended = listed.runs
        .filter((item) => !existingIds.has(item.id))
        .map(withClock);
      for (const item of appended) {
        runStatusTracker.recordSilent(item);
      }
      update({
        runs: [...cache.runs, ...appended],
        runsNextCursor: listed.nextCursor,
        hasPaginatedRuns: true,
        loadingMoreRuns: false,
        loadError: "",
      });
    } catch (error) {
      if (epoch !== activeSessionEpoch) return;
      update({
        loadingMoreRuns: false,
        notice: error instanceof Error ? error.message : "Could not load more runs.",
      });
    }
  },
  async deleteRunById(id: string) {
    const epoch = activeSessionEpoch;
    try {
      await deleteRun(id);
      if (epoch !== activeSessionEpoch) return true;
      toastStore.dismissByRun(id);
      const graphs = { ...cache.graphs };
      const reports = { ...cache.reports };
      const traces = { ...cache.traces };
      const activity = { ...cache.activity };
      const decisions = { ...cache.decisions };
      const missing = { ...cache.missing };
      const disconnected = { ...cache.disconnected };
      delete graphs[id];
      delete reports[id];
      delete traces[id];
      delete activity[id];
      delete decisions[id];
      delete missing[id];
      delete disconnected[id];
      const runsSummary = cache.runsSummary
        ? {
            ...cache.runsSummary,
            totalRuns: Math.max(0, cache.runsSummary.totalRuns - 1),
            pendingReviewRuns: cache.runsSummary.pendingReviewRuns.filter(
              (item) => item.id !== id,
            ),
          }
        : null;
      update({
        runs: cache.runs.filter((item) => item.id !== id),
        runsSummary,
        graphs,
        reports,
        traces,
        activity,
        decisions,
        missing,
        disconnected,
        notice: "Run deleted.",
      });
      void refreshRunsSummary(cache.runsMineOnly);
      return true;
    } catch (error) {
      if (epoch !== activeSessionEpoch) return false;
      update({
        notice: error instanceof Error ? error.message : "Could not delete run.",
      });
      return false;
    }
  },
  async setRunsMineOnly(mine: boolean) {
    const epoch = activeSessionEpoch;
    update({ runsMineOnly: mine, hasPaginatedRuns: false, runsNextCursor: null });
    try {
      const [listed, summary] = await Promise.all([
        listRuns({ mine }),
        getRunsSummary({ mine }).catch(() => null),
      ]);
      if (epoch !== activeSessionEpoch) return;
      const nextRuns = listed.runs.map(withClock);
      emitRunTransitions(nextRuns);
      update({
        runs: nextRuns,
        runsNextCursor: listed.nextCursor,
        hasPaginatedRuns: false,
        ...(summary ? { runsSummary: summary } : {}),
        loadError: "",
      });
    } catch (error) {
      if (epoch !== activeSessionEpoch) return;
      if (error instanceof ApiError && error.status === 401) return;
      update({ loadError: error instanceof Error ? error.message : "The API is unreachable." });
    }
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
      emitRunTransitions([run]);
      update({
        decisions: {
          ...cache.decisions,
          [id]: { decision, note, at: new Date().toISOString() },
        },
        notice: decision === "approved" ? "Approval sent." : "Revision sent.",
      });
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
    } catch (error) {
      update({
        notice:
          error instanceof Error ? error.message : "That approval decision was rejected.",
      });
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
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
      emitRunTransitions([run]);
      update({ notice: "Plan approved. Starting research." });
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
      return true;
    } catch (error) {
      update({
        notice: error instanceof Error ? error.message : "Plan approval was rejected.",
      });
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
      return false;
    }
  },
  async replanRunRequest(id: string, note: string) {
    const current = cache.runs.find((item) => item.id === id);
    const planSnapshotHash = current?.approval?.planSnapshotHash;
    try {
      const run = await replanRun(id, note, planSnapshotHash);
      rememberRun(run);
      emitRunTransitions([run]);
      update({ notice: "Re-plan requested." });
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
      return true;
    } catch (error) {
      update({
        notice: error instanceof Error ? error.message : "Re-plan request was rejected.",
      });
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
      return false;
    }
  },
  async previewControl(id: string, status: RunStatus, note?: string) {
    void note;
    const action = status === "paused" ? "pause" : status === "cancelled" ? "cancel" : "resume";
    try {
      const run = await postControl(id, action);
      rememberRun(run);
      if (action === "pause" || action === "cancel") {
        runStatusTracker.recordSilent(run);
        toastStore.dismissByRun(id);
      } else {
        emitRunTransitions([run]);
      }
      await refreshRun(id);
      void refreshRunsSummary(cache.runsMineOnly);
    } catch (error) {
      update({ notice: error instanceof Error ? error.message : "That control was rejected." });
    }
  },
  announce(message: string) {
    update({ notice: message });
  },
};

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { status, user, isAdmin } = useAuth();
  const snapshot = useSyncExternalStore(subscribe, readCache, readCache);

  useEffect(() => {
    activePathname = pathname;
  }, [pathname]);

  useEffect(() => {
    return onSessionCleared(() => {
      resetWorkspaceCache(null);
    });
  }, []);

  useEffect(() => {
    if (status === "loading") return;
    if (status !== "authenticated" || !user) {
      if (cache.ownerId !== null || cache.runs.length > 0 || cache.evaluations !== null) {
        resetWorkspaceCache(null);
      }
      return;
    }

    if (cache.ownerId !== user.id) {
      resetWorkspaceCache(user.id);
    }

    const epoch = activeSessionEpoch;
    let stop = false;
    void (async () => {
      try {
        const mine = isAdmin ? cache.runsMineOnly : false;
        const [health, listed, profileRes, summary] = await Promise.all([
          getHealth(),
          listRuns({ mine }),
          listProfiles().catch(() => ({ profiles: [] as GuardrailProfile[] })),
          getRunsSummary({ mine }).catch(() => null),
        ]);
        if (stop || epoch !== activeSessionEpoch) return;
        const nextRuns = mergeListedRuns(cache.runs, listed.runs).map(withClock);
        runStatusTracker.seed(nextRuns, user.id);
        lastListPollAtMs = Date.now();
        update({
          ownerId: user.id,
          health,
          runs: nextRuns,
          profiles: profileRes.profiles,
          profilesLoaded: true,
          runsNextCursor: listed.nextCursor,
          hasPaginatedRuns: false,
          ...(summary ? { runsSummary: summary } : {}),
          loadError: "",
        });
      } catch (error) {
        if (stop || epoch !== activeSessionEpoch) return;
        if (error instanceof ApiError && error.status === 401) return;
        update({
          loadError: error instanceof Error ? error.message : "The API is unreachable.",
        });
      }
    })();

    return () => {
      stop = true;
    };
  }, [isAdmin, status, user]);

  const owned = status === "authenticated" && Boolean(user) && snapshot.ownerId === user?.id;
  const hasActive =
    owned && (hasActiveRuns(snapshot.runs) || (snapshot.runsSummary?.activeRuns ?? 0) > 0);
  const hasNonTerminal =
    owned &&
    (hasNonTerminalRuns(snapshot.runs) ||
      (snapshot.runsSummary?.activeRuns ?? 0) > 0 ||
      (snapshot.runsSummary?.pendingReviewCount ?? 0) > 0);
  const pollMineOnly = isAdmin ? snapshot.runsMineOnly : false;

  useEffect(() => {
    if (!owned || !hasActive) return;

    let intervalId: number | null = null;
    const stopInterval = () => {
      if (intervalId !== null) {
        window.clearInterval(intervalId);
        intervalId = null;
      }
    };
    const startInterval = () => {
      if (intervalId !== null || document.visibilityState === "hidden") return;
      intervalId = window.setInterval(() => {
        if (document.visibilityState === "hidden") {
          stopInterval();
          return;
        }
        void pollRunsList(pollMineOnly);
      }, BACKGROUND_POLL_INTERVAL_MS);
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        stopInterval();
      } else {
        void pollRunsList(pollMineOnly, { minIntervalMs: FOCUS_REFRESH_COOLDOWN_MS });
        startInterval();
      }
    };

    startInterval();
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      stopInterval();
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [hasActive, owned, pollMineOnly]);

  useEffect(() => {
    if (!owned || !hasNonTerminal) return;

    const handleReturn = () => {
      if (document.visibilityState === "hidden") return;
      void pollRunsList(pollMineOnly, { minIntervalMs: FOCUS_REFRESH_COOLDOWN_MS });
    };

    window.addEventListener("focus", handleReturn);
    document.addEventListener("visibilitychange", handleReturn);
    return () => {
      window.removeEventListener("focus", handleReturn);
      document.removeEventListener("visibilitychange", handleReturn);
    };
  }, [hasNonTerminal, owned, pollMineOnly]);

  const refreshEvaluations = useCallback(
    async (scope?: EvaluationScope) => {
      if (!isAdmin) return;
      const epoch = activeSessionEpoch;
      const target = scope ?? cache.evaluationScope;
      try {
        const evaluations = await getEvaluations(target);
        if (epoch !== activeSessionEpoch) return;
        update({ evaluations, evaluationScope: target, loadError: "" });
      } catch (error) {
        if (epoch !== activeSessionEpoch) return;
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) return;
        update({ loadError: error instanceof Error ? error.message : "The API is unreachable." });
      }
    },
    [isAdmin],
  );

  const setEvaluationScope = useCallback(
    async (scope: EvaluationScope) => {
      if (!isAdmin) return;
      update({ evaluationScope: scope });
      await refreshEvaluations(scope);
    },
    [isAdmin, refreshEvaluations],
  );

  const runBenchmarks = useCallback(
    async (input: EvaluationRunRequest): Promise<EvaluationRunResponse> => {
      if (!isAdmin) {
        throw new ApiError(403, "Administrator access is required to run benchmarks.");
      }
      const epoch = activeSessionEpoch;
      const response = await runEvaluations({ autoApprove: true, ...input });
      const count = Object.keys(response.runIds).length;
      const modeLabel = response.mode === "demo" ? "simulated" : "live";
      update({
        notice: `Started ${count} ${modeLabel} benchmark ${count === 1 ? "run" : "runs"}.`,
      });
      const [listed, evaluations, summary] = await Promise.all([
        listRuns({ mine: cache.runsMineOnly }),
        getEvaluations(cache.evaluationScope),
        getRunsSummary({ mine: cache.runsMineOnly }).catch(() => null),
      ]);
      if (epoch === activeSessionEpoch) {
        const nextRuns = mergeListedRuns(cache.runs, listed.runs).map(withClock);
        emitRunTransitions(nextRuns);
        update({
          runs: nextRuns,
          ...(cache.hasPaginatedRuns ? {} : { runsNextCursor: listed.nextCursor }),
          ...(summary ? { runsSummary: summary } : {}),
          evaluations,
          loadError: "",
        });
      }
      return response;
    },
    [isAdmin],
  );

  const exportEvaluations = useCallback(
    async (scope?: EvaluationScope) => {
      if (!isAdmin) return;
      const target = scope ?? cache.evaluationScope;
      try {
        await downloadEvaluationsExport(target);
        update({ notice: "Exported evaluation results." });
      } catch (error) {
        update({ notice: error instanceof Error ? error.message : "Export failed." });
      }
    },
    [isAdmin],
  );

  const value = useMemo<Workspace>(() => {
    const runs = owned ? snapshot.runs.map(withClock) : [];
    const runsSummary = owned ? snapshot.runsSummary : null;
    const pendingReviewRuns = owned
      ? getPendingReviewRuns(runs, runsSummary?.pendingReviewRuns)
      : [];
    const pendingReviewCount = owned
      ? resolvePendingReviewCount(runs, runsSummary)
      : 0;
    const evaluations = owned && isAdmin && snapshot.evaluations ? snapshot.evaluations : emptyEvaluations;
    return {
      ...baseActions,
      runs,
      runsMineOnly: owned ? snapshot.runsMineOnly : false,
      profiles: owned ? snapshot.profiles : [],
      profilesLoaded: owned ? snapshot.profilesLoaded : false,
      runsSummary,
      pendingReviewRuns,
      pendingReviewCount,
      hasMoreRuns: owned ? snapshot.runsNextCursor !== null : false,
      loadingMoreRuns: owned ? snapshot.loadingMoreRuns : false,
      evaluations,
      evaluationScope: snapshot.evaluationScope,
      health: owned ? snapshot.health : null,
      notice: owned ? snapshot.notice : "",
      loadError: owned ? snapshot.loadError : "",
      getRun: (id) => (owned ? snapshot.runs.find((run) => run.id === id) : undefined),
      getGraph: (id) => (owned ? snapshot.graphs[id] : undefined),
      getTrace: (id) => (owned ? snapshot.traces[id] : undefined),
      getActivity: (id) => (owned ? snapshot.activity[id] ?? [] : []),
      getReport: (id) => (owned ? snapshot.reports[id] : undefined),
      isMissing: (id) => (owned ? Boolean(snapshot.missing[id]) : false),
      isDisconnected: (id) => (owned ? Boolean(snapshot.disconnected[id]) : false),
      approvalFor: (id) => (owned ? snapshot.decisions[id] : undefined),
      setEvaluationScope,
      refreshEvaluations,
      runBenchmarks,
      exportEvaluations,
    };
  }, [
    exportEvaluations,
    isAdmin,
    owned,
    refreshEvaluations,
    runBenchmarks,
    setEvaluationScope,
    snapshot,
  ]);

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
