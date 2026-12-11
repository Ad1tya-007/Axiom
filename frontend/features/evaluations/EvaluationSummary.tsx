"use client";

import { MetricDisplay } from "@/components/ui/MetricDisplay";
import { EfficiencyChart, HistoryChart, RecoveryChart } from "@/features/evaluations/Charts";
import { formatPercent } from "@/lib/formatters";
import { useWorkspace } from "@/lib/workspace";

const scopeLabel = {
  all: "All runs (benchmarks + research runs)",
  benchmarks: "Benchmark suite only",
  runs: "Research runs only",
} as const;

export function EvaluationSummary() {
  const { evaluations, evaluationScope } = useWorkspace();
  const previous = evaluations.history.at(-2)?.completion;
  const latest = evaluations.history.at(-1)?.completion;
  const showTrend = previous != null && latest != null;
  const delta = showTrend ? Math.round((latest - previous) * 100) : 0;
  const recovered = evaluations.recovery.reduce((sum, bar) => sum + bar.recovered, 0);
  const injected = evaluations.recovery.reduce((sum, bar) => sum + bar.total, 0);
  const historyIsRuns = evaluations.historyKind === "runs";

  return (
    <div className="stack-lg">
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12, marginBottom: 8 }}>
          <p className="meta">
            {evaluations.suiteVersion || "axiom-rubric-1"} · {scopeLabel[evaluationScope]}
          </p>
        </div>
        <div className="eval-metrics">
          {evaluations.metrics.map((metric) => {
            const hasDisplayValue = metric.displayValue != null && metric.displayValue !== "";
            const value = hasDisplayValue
              ? metric.displayValue!
              : formatPercent(metric.numerator, metric.denominator);
            const detail =
              metric.detail ??
              (metric.denominator === 0 ? "—" : `${metric.numerator} / ${metric.denominator}`);
            return (
              <MetricDisplay
                key={metric.id}
                label={metric.label}
                value={value}
                detail={detail}
                hint={metric.hint}
                trend={
                  metric.id === "completion" && showTrend
                    ? `${delta >= 0 ? "+" : ""}${delta} pts vs the previous ${historyIsRuns ? "run" : "suite"}`
                    : undefined
                }
              />
            );
          })}
        </div>
      </div>
      <div className="chart-grid">
        <section className="panel chart-card">
          <h2>Recovery by injected failure</h2>
          {evaluations.recovery.length === 0 ? (
            <p className="meta" style={{ marginTop: 8 }}>
              No injected failures have been run yet. Select a fault in the benchmark runner below to test recovery.
            </p>
          ) : (
            <>
              <p className="meta" style={{ marginTop: 4 }}>
                {recovered} of {injected} injected runs reached a valid terminal state.
              </p>
              <RecoveryChart bars={evaluations.recovery} />
            </>
          )}
        </section>
        <section className="panel chart-card">
          <h2>Quality and tool calls</h2>
          <p className="meta" style={{ marginTop: 4 }}>
            Filled marks are citation precision. Rings are evidence coverage.
          </p>
          <EfficiencyChart points={evaluations.efficiency} />
        </section>
        <section className="panel chart-card" style={{ gridColumn: "1 / -1" }}>
          <h2>
            {historyIsRuns ? "Completion across finished research runs" : "Completion across finished suites"}
          </h2>
          {evaluations.history.length === 0 ? (
            <p className="meta" style={{ marginTop: 8 }}>Not run</p>
          ) : (
            <HistoryChart
              points={evaluations.history}
              label={
                historyIsRuns
                  ? "Cumulative completion rate across finished research runs"
                  : "Completion rate for finished evaluation suites"
              }
            />
          )}
        </section>
      </div>
    </div>
  );
}
