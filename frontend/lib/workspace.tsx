"use client";

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { fixtureActivity } from "@/fixtures/activity";
import { fixtureGraphs, previewGraph } from "@/fixtures/graph";
import { reportFor } from "@/fixtures/report";
import { fixtureRuns } from "@/fixtures/runs";
import { evaluationFixture } from "@/fixtures/evaluations";
import type {
  ActivityEvent,
  ApprovalDecision,
  ControlPreview,
  Graph,
  Report,
  Run,
  RunConfig,
  RunStatus,
} from "@/lib/types";

const STORAGE_KEY = "axiom-demo-preview-v1";

type PreviewState = {
  localRuns: Run[];
  approvals: Record<string, ApprovalDecision>;
  controls: Record<string, ControlPreview>;
};

type Workspace = {
  runs: Run[];
  evaluations: typeof evaluationFixture;
  notice: string;
  getRun: (id: string) => Run | undefined;
  getGraph: (id: string) => Graph | undefined;
  getActivity: (id: string) => ActivityEvent[];
  getReport: (id: string) => Report | undefined;
  approvalFor: (id: string) => ApprovalDecision | undefined;
  startRun: (input: { question: string; config: RunConfig }) => Run;
  recordApproval: (id: string, decision: ApprovalDecision["decision"], note: string) => void;
  previewControl: (id: string, status: RunStatus, note: string) => void;
  announce: (message: string) => void;
};

const WorkspaceContext = createContext<Workspace | null>(null);

const emptyPreview: PreviewState = { localRuns: [], approvals: {}, controls: {} };

const previewListeners = new Set<() => void>();
let previewState: PreviewState = emptyPreview;
let previewLoaded = false;

function readPreview() {
  if (!previewLoaded && typeof window !== "undefined") {
    previewLoaded = true;
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as PreviewState;
        if (parsed && Array.isArray(parsed.localRuns)) previewState = parsed;
      }
    } catch {
      /* Ignore unreadable preview state. */
    }
  }
  return previewState;
}

function writePreview(next: PreviewState) {
  previewState = next;
  previewLoaded = true;
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    /* Ignore a full or blocked session store. */
  }
  previewListeners.forEach((listener) => listener());
}

function subscribePreview(listener: () => void) {
  previewListeners.add(listener);
  return () => previewListeners.delete(listener);
}

function applyControl(run: Run, controls: Record<string, ControlPreview>): Run {
  const control = controls[run.id];
  if (!control) return run;
  return { ...run, status: control.status, phase: control.note };
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const preview = useSyncExternalStore(subscribePreview, readPreview, () => emptyPreview);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!notice) return;
    const timeout = window.setTimeout(() => setNotice(""), 2400);
    return () => window.clearTimeout(timeout);
  }, [notice]);

  const graphs = useMemo(() => {
    const map: Record<string, Graph> = { ...fixtureGraphs };
    for (const run of preview.localRuns) map[run.id] = previewGraph(run);
    return map;
  }, [preview.localRuns]);

  const value = useMemo<Workspace>(() => {
    const runs = [...preview.localRuns, ...fixtureRuns].map((run) =>
      applyControl(run, preview.controls),
    );

    return {
      runs,
      evaluations: evaluationFixture,
      notice,
      getRun: (id) => runs.find((run) => run.id === id),
      getGraph: (id) => graphs[id],
      getActivity: (id) => {
        const extra: ActivityEvent[] = [];
        const approval = preview.approvals[id];
        if (approval) {
          extra.push({
            id: `approval-${id}`,
            at: approval.at,
            severity: "info",
            message:
              approval.decision === "approved"
                ? "Approval recorded locally. Synthesis was not started."
                : "Revision note recorded locally. No worker received it.",
            taskLabel: "Preview",
          });
        }
        const control = preview.controls[id];
        if (control) {
          extra.push({
            id: `control-${id}`,
            at: new Date().toISOString(),
            severity: "warning",
            message: control.note,
            taskLabel: "Preview",
          });
        }
        const local = preview.localRuns.find((run) => run.id === id);
        const seeded: ActivityEvent[] = local
          ? [
              {
                id: `local-${id}`,
                at: local.updatedAt,
                severity: "info",
                message: "Run recorded in the browser. No worker is connected.",
                taskLabel: "Preview",
              },
            ]
          : (fixtureActivity[id] ?? []);
        return [...extra, ...seeded];
      },
      getReport: (id) => reportFor(id),
      approvalFor: (id) => preview.approvals[id],
      startRun: ({ question, config }) => {
        const now = new Date().toISOString();
        const run: Run = {
          id: `run_${Math.random().toString(16).slice(2, 8)}`,
          question: question.trim(),
          status: "queued",
          sourceCount: 0,
          startedAt: null,
          updatedAt: now,
          completedAt: null,
          durationMs: null,
          phase: "Local preview",
          config,
          preview: true,
          hasReport: false,
        };
        writePreview({ ...readPreview(), localRuns: [run, ...readPreview().localRuns] });
        setNotice("Local preview saved. Nothing was sent to a worker.");
        return run;
      },
      recordApproval: (id, decision, note) => {
        const record: ApprovalDecision = { decision, note, at: new Date().toISOString() };
        const current = readPreview();
        writePreview({ ...current, approvals: { ...current.approvals, [id]: record } });
        setNotice(
          decision === "approved"
            ? "Approval stored in this browser only."
            : "Revision note stored in this browser only.",
        );
      },
      previewControl: (id, status, note) => {
        const current = readPreview();
        writePreview({ ...current, controls: { ...current.controls, [id]: { status, note } } });
        setNotice(note);
      },
      announce: (message) => setNotice(message),
    };
  }, [graphs, notice, preview]);

  return (
    <WorkspaceContext.Provider value={value}>
      {children}
      <div className="sr-only" aria-live="polite">
        {notice}
      </div>
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return workspace;
}
