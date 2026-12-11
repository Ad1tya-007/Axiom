"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import {
  Dialog,
  DialogBackdrop,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@ui-sdk/react/dialog";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@ui-sdk/react/select";
import {
  AlertTriangle,
  ChevronDown,
  Download,
  LoaderCircle,
  Play,
  RefreshCw,
  Square,
} from "lucide-react";
import { PageHeader } from "@/components/ui/PageHeader";
import { BenchmarkTable } from "@/features/evaluations/BenchmarkTable";
import { EvaluationSummary } from "@/features/evaluations/EvaluationSummary";
import { UserRunsTable } from "@/features/evaluations/UserRunsTable";
import { modelOptions } from "@/lib/formatters";
import type {
  BenchmarkRow,
  EvaluationFault,
  EvaluationScope,
  ModelId,
} from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const categories = ["All", "Technical", "Factual", "Science", "History", "Current"] as const;
type CategoryFilter = (typeof categories)[number];

const faultOptions: { value: "none" | EvaluationFault; label: string }[] = [
  { value: "none", label: "No injected fault" },
  { value: "timeout", label: "Timeout (retry recovery)" },
  { value: "rate_limit", label: "Rate limit (429 backoff)" },
  { value: "malformed_output", label: "Malformed plan JSON (repair)" },
  { value: "database_interrupt", label: "Database interrupt (resume)" },
];

type PendingBatch = {
  questionIds: "all" | string[];
  label: string;
  count: number;
};

export function EvaluationsScreen() {
  const {
    evaluations,
    evaluationScope,
    health,
    loadError,
    setEvaluationScope,
    refreshEvaluations,
    runBenchmarks,
    previewControl,
    exportEvaluations,
    announce,
  } = useWorkspace();

  const serverDemo = health?.demoMode !== false;
  const [execMode, setExecMode] = useState<"live" | "demo">("live");
  const [model, setModel] = useState<ModelId>("gpt-4o-mini");
  const [fault, setFault] = useState<"none" | EvaluationFault>("none");
  const [category, setCategory] = useState<CategoryFilter>("All");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [startingIds, setStartingIds] = useState<Set<string>>(() => new Set());
  const [startingBatch, setStartingBatch] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [actionError, setActionError] = useState("");
  const [confirmBatch, setConfirmBatch] = useState<PendingBatch | null>(null);

  const effectiveMode: "demo" | "live" = serverDemo ? "demo" : execMode;
  const activeRuns = evaluations.activeRuns ?? [];
  const userRuns = evaluations.userRuns ?? [];
  const counts = evaluations.counts;
  const hasActiveWork =
    activeRuns.length > 0 || (counts?.userRunsActive ?? 0) > 0;

  useEffect(() => {
    void refreshEvaluations(evaluationScope);
  }, [evaluationScope, refreshEvaluations]);

  useEffect(() => {
    if (!hasActiveWork) return;
    const timer = window.setInterval(() => {
      void refreshEvaluations(evaluationScope);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hasActiveWork, evaluationScope, refreshEvaluations]);

  const visibleBenchmarks = useMemo<BenchmarkRow[]>(() => {
    if (category === "All") return evaluations.benchmarks;
    return evaluations.benchmarks.filter((row) => row.category === category);
  }, [evaluations.benchmarks, category]);

  function toggleSelect(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleSelectAll(ids: string[], checked: boolean) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      for (const id of ids) {
        if (checked) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }

  async function executeRun(
    questionIds: "all" | string[],
    overrideMode?: "demo" | "live",
  ) {
    const modeToUse = overrideMode ?? effectiveMode;
    const idsList =
      questionIds === "all"
        ? evaluations.benchmarks.map((row) => row.id)
        : questionIds;
    setActionError("");
    setStartingBatch(idsList.length > 1);
    setStartingIds((prev) => {
      const next = new Set(prev);
      idsList.forEach((id) => next.add(id));
      return next;
    });
    try {
      await runBenchmarks({
        questionIds,
        autoApprove: true,
        fault: fault === "none" ? null : fault,
        model: modeToUse === "live" ? model : undefined,
        depth: "survey",
        budget: "standard",
        mode: modeToUse,
      });
      if (questionIds !== "all" && idsList.length > 1) {
        setSelectedIds(new Set());
      }
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not start benchmark evaluation.",
      );
    } finally {
      setStartingBatch(false);
      setStartingIds((prev) => {
        const next = new Set(prev);
        idsList.forEach((id) => next.delete(id));
        return next;
      });
    }
  }

  function requestBatchRun(questionIds: "all" | string[], label: string, count: number) {
    if (effectiveMode === "live" && count > 1) {
      setConfirmBatch({ questionIds, label, count });
      return;
    }
    void executeRun(questionIds);
  }

  async function handleCancelRun(runId: string) {
    setActionError("");
    await previewControl(runId, "cancelled");
    await refreshEvaluations(evaluationScope);
    announce("Cancellation requested.");
  }

  async function handleCancelAllActive() {
    setActionError("");
    await Promise.all(activeRuns.map((item) => previewControl(item.runId, "cancelled")));
    await refreshEvaluations(evaluationScope);
    announce("Cancelled active benchmark runs.");
  }

  async function handleManualRefresh() {
    setRefreshing(true);
    try {
      await refreshEvaluations(evaluationScope);
    } finally {
      setRefreshing(false);
    }
  }

  const selectedArray = Array.from(selectedIds);
  const totalScoped =
    (counts?.benchmarksScored ?? 0) + (counts?.userRunsScored ?? 0);

  return (
    <div className="page">
      <div className="stack-lg" style={{ maxWidth: 1120 }}>
        <PageHeader
          title="Evaluations"
          subtitle="Measure research quality, citation precision, and recovery behavior across user runs and benchmarks."
          actions={
            <div className="eval-header-actions">
              <SegmentedControl
                aria-label="Evaluation scope"
                value={evaluationScope}
                onValueChange={(value) => {
                  if (value) void setEvaluationScope(value as EvaluationScope);
                }}
              >
                <SegmentedControlIndicator />
                <SegmentedControlItem value="all">
                  All ({totalScoped})
                </SegmentedControlItem>
                <SegmentedControlItem value="benchmarks">
                  Benchmarks ({counts?.benchmarksScored ?? 0}/{counts?.benchmarksTotal ?? 20})
                </SegmentedControlItem>
                <SegmentedControlItem value="runs">
                  Research runs ({counts?.userRunsScored ?? 0})
                </SegmentedControlItem>
              </SegmentedControl>
              <button
                type="button"
                className="btn"
                onClick={() => void handleManualRefresh()}
                disabled={refreshing}
                aria-label="Refresh evaluations"
              >
                <RefreshCw aria-hidden="true" />
                Refresh
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => void exportEvaluations(evaluationScope)}
              >
                <Download aria-hidden="true" />
                Export
              </button>
            </div>
          }
        />

        {loadError ? (
          <p className="banner banner-error" style={{ margin: 0 }} role="alert">
            {loadError}
          </p>
        ) : null}
        {actionError ? (
          <p className="banner banner-error" style={{ margin: 0 }} role="alert">
            {actionError}
          </p>
        ) : null}

        {activeRuns.length > 0 ? (
          <section className="panel panel-pad eval-active-strip" aria-live="polite">
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="badge" data-status="running">
                  <LoaderCircle aria-hidden="true" />
                  Running {activeRuns.length} {activeRuns.length === 1 ? "benchmark" : "benchmarks"}
                </span>
                <span className="meta">
                  Auto-updating every 2s as the worker finishes tasks.
                </span>
              </div>
              {activeRuns.length > 1 ? (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void handleCancelAllActive()}
                >
                  <Square aria-hidden="true" />
                  Cancel all
                </button>
              ) : null}
            </div>
            <div className="eval-active-chips">
              {activeRuns.map((item) => (
                <div key={item.runId} className="eval-active-chip">
                  <Link href={`/runs/${item.runId}`} className="question-link" style={{ display: "inline" }}>
                    <span className="meta" style={{ color: "var(--text-primary)" }}>{item.questionId}</span>
                  </Link>
                  <span className="meta">· {item.phase}</span>
                  {item.fault ? <span className="meta">· {item.fault}</span> : null}
                  <span className="meta">· {item.simulated ? "sim" : item.model || "live"}</span>
                  <button
                    type="button"
                    className="icon-button"
                    style={{ minHeight: 22, width: 22, padding: 0 }}
                    onClick={() => void handleCancelRun(item.runId)}
                    aria-label={`Cancel active run ${item.questionId}`}
                    title="Cancel run"
                  >
                    <Square aria-hidden="true" />
                  </button>
                </div>
              ))}
            </div>
          </section>
        ) : null}

        <EvaluationSummary />

        {evaluationScope === "all" || evaluationScope === "runs" ? (
          <section aria-labelledby="user-runs-heading">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, marginBottom: 8 }}>
              <h2 id="user-runs-heading" className="section-heading">
                Evaluated research runs
              </h2>
              <span className="meta">
                Automatically scored on completion using citation validation and critic evidence support.
              </span>
            </div>
            <UserRunsTable rows={userRuns} onCancel={(runId) => void handleCancelRun(runId)} />
          </section>
        ) : null}

        {evaluationScope === "all" || evaluationScope === "benchmarks" ? (
          <section aria-labelledby="bench-heading" className="stack-md">
            <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "baseline", gap: 12 }}>
              <h2 id="bench-heading" className="section-heading">
                Benchmark questions
              </h2>
              <span className="meta">
                {evaluations.suiteVersion || "axiom-rubric-1"} · 20 fixed rubric questions · auto-approved on launch
              </span>
            </div>

            <div className="panel panel-pad eval-runner-bar">
              <div className="eval-runner-controls">
                <div className="field">
                  <span className="meta-label" id="eval-mode-label">Execution mode</span>
                  {serverDemo ? (
                    <span className="badge" data-status="queued" style={{ minHeight: 32, padding: "0 10px" }}>
                      Simulated · Demo mode ($0)
                    </span>
                  ) : (
                    <SegmentedControl
                      aria-labelledby="eval-mode-label"
                      value={execMode}
                      onValueChange={(value) => value && setExecMode(value as "live" | "demo")}
                    >
                      <SegmentedControlIndicator />
                      <SegmentedControlItem value="live">
                        Live ({health?.provider ?? "openai+tavily"})
                      </SegmentedControlItem>
                      <SegmentedControlItem value="demo">
                        Simulated ($0)
                      </SegmentedControlItem>
                    </SegmentedControl>
                  )}
                </div>

                {!serverDemo && effectiveMode === "live" ? (
                  <div className="field">
                    <span className="meta-label" id="eval-model-label">Model</span>
                    <Select value={model} onValueChange={(value) => value && setModel(value as ModelId)}>
                      <SelectTrigger aria-labelledby="eval-model-label">
                        <SelectValue />
                        <ChevronDown aria-hidden="true" />
                      </SelectTrigger>
                      <SelectContent>
                        {modelOptions.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {option.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                ) : null}

                <div className="field">
                  <span className="meta-label" id="eval-fault-label">Fault injection</span>
                  <Select
                    value={fault}
                    onValueChange={(value) => value && setFault(value as "none" | EvaluationFault)}
                  >
                    <SelectTrigger aria-labelledby="eval-fault-label">
                      <SelectValue />
                      <ChevronDown aria-hidden="true" />
                    </SelectTrigger>
                    <SelectContent>
                      {faultOptions.map((option) => (
                        <SelectItem key={option.value} value={option.value}>
                          {option.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="field">
                  <span className="meta-label" id="eval-category-label">Category</span>
                  <Select
                    value={category}
                    onValueChange={(value) => value && setCategory(value as CategoryFilter)}
                  >
                    <SelectTrigger aria-labelledby="eval-category-label">
                      <SelectValue />
                      <ChevronDown aria-hidden="true" />
                    </SelectTrigger>
                    <SelectContent>
                      {categories.map((cat) => (
                        <SelectItem key={cat} value={cat}>
                          {cat === "All" ? "All categories (20)" : `${cat} (4)`}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="eval-runner-actions">
                {selectedArray.length > 0 ? (
                  <>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={startingBatch}
                      onClick={() =>
                        requestBatchRun(
                          selectedArray,
                          `${selectedArray.length} selected ${selectedArray.length === 1 ? "question" : "questions"}`,
                          selectedArray.length,
                        )
                      }
                    >
                      <Play aria-hidden="true" />
                      Run selected ({selectedArray.length})
                    </button>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => setSelectedIds(new Set())}
                    >
                      Clear
                    </button>
                  </>
                ) : category !== "All" ? (
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={startingBatch || visibleBenchmarks.length === 0}
                    onClick={() =>
                      requestBatchRun(
                        visibleBenchmarks.map((row) => row.id),
                        `${category} category (${visibleBenchmarks.length} questions)`,
                        visibleBenchmarks.length,
                      )
                    }
                  >
                    <Play aria-hidden="true" />
                    Run {category} ({visibleBenchmarks.length})
                  </button>
                ) : null}

                <button
                  type="button"
                  className={selectedArray.length === 0 && category === "All" ? "btn btn-primary" : "btn"}
                  disabled={startingBatch || evaluations.benchmarks.length === 0}
                  onClick={() =>
                    requestBatchRun(
                      "all",
                      `all ${evaluations.benchmarks.length} benchmark questions`,
                      evaluations.benchmarks.length,
                    )
                  }
                >
                  <Play aria-hidden="true" />
                  Run all {evaluations.benchmarks.length || 20}
                  {effectiveMode === "demo" ? " (sim)" : " (live)"}
                </button>
              </div>
              <p className="meta" style={{ margin: 0, width: "100%" }}>
                {effectiveMode === "live"
                  ? `Live mode uses ${model} at survey depth. Click Run on any single row for a cheap 1-question check; multi-question live runs ask for confirmation.`
                  : "Simulated mode uses Axiom's fixture provider ($0 API cost) and runs through the full Postgres worker, critic, and citation validator."}
              </p>
            </div>

            <BenchmarkTable
              rows={visibleBenchmarks}
              selectedIds={selectedIds}
              onToggleSelect={toggleSelect}
              onToggleSelectAll={toggleSelectAll}
              onRunOne={(id) => void executeRun([id])}
              onCancelRun={(runId) => void handleCancelRun(runId)}
              startingIds={startingIds}
            />
          </section>
        ) : null}
      </div>

      <Dialog open={confirmBatch != null} onOpenChange={(open) => !open && setConfirmBatch(null)}>
        <DialogBackdrop />
        <DialogContent>
          <div className="dialog-body">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle aria-hidden="true" style={{ width: 18, height: 18, color: "var(--status-warning)" }} />
              <DialogTitle className="section-heading">Confirm live benchmark batch</DialogTitle>
            </div>
            <DialogDescription className="body-copy" style={{ marginTop: 10 }}>
              You are about to start <strong>{confirmBatch?.label}</strong> in{" "}
              <strong>Live mode</strong> ({health?.provider ?? "openai+tavily"}). Each question creates a real research run using{" "}
              <strong>{model}</strong> at survey depth
              {fault !== "none" ? ` with fault "${fault}"` : ""}.
            </DialogDescription>
            <p className="meta" style={{ marginTop: 8 }}>
              To test the full evaluation pipeline or fault recovery without OpenAI/Tavily spend, you can run this batch in Simulated ($0) mode instead.
            </p>
            <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "flex-end", gap: 8, marginTop: 18 }}>
              <button
                type="button"
                className="btn"
                onClick={() => setConfirmBatch(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  const batch = confirmBatch;
                  setConfirmBatch(null);
                  if (batch) void executeRun(batch.questionIds, "demo");
                }}
              >
                Run simulated ($0) instead
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  const batch = confirmBatch;
                  setConfirmBatch(null);
                  if (batch) void executeRun(batch.questionIds, "live");
                }}
              >
                Start {confirmBatch?.count} live runs
              </button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
