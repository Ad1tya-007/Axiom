"use client";

import { MetricDisplay } from "@/components/ui/MetricDisplay";
import { EfficiencyChart, HistoryChart, RecoveryChart } from "@/features/evaluations/Charts";
import { formatPercent } from "@/lib/formatters";
import { useWorkspace } from "@/lib/workspace";

export function EvaluationSummary() {
  const { evaluations } = useWorkspace();
  const previous = evaluations.history.at(-2)?.completion ?? 0;
  const latest = evaluations.history.at(-1)?.completion ?? 0;
  const delta = Math.round((latest - previous) * 100);

  return (
    <div className="stack-lg">
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginBottom: 8 }}>
          <p className="sample-pill">Sample evaluation</p>
          <p className="meta">{evaluations.suiteVersion}</p>
        </div>
        <div className="eval-metrics">
          {evaluations.metrics.map((metric) => (
            <MetricDisplay
              key={metric.id}
              label={metric.label}
              value={formatPercent(metric.numerator, metric.denominator)}
              detail={`${metric.numerator} / ${metric.denominator}`}
              hint={metric.hint}
              trend={
                metric.id === "completion"
                  ? `${delta >= 0 ? "+" : ""}${delta} pts vs the previous sample window (${Math.round(previous * 100)}% → ${Math.round(latest * 100)}%)`
                  : undefined
              }
            />
          ))}
        </div>
      </div>
      <div className="chart-grid">
        <section className="panel chart-card">
          <h2>Recovery by injected failure</h2>
          <p className="meta">17 of 22 injected runs reached a valid terminal state.</p>
          <RecoveryChart bars={evaluations.recovery} />
        </section>
        <section className="panel chart-card">
          <h2>Quality and tool calls</h2>
          <p className="meta">Filled marks are citation precision. Rings are evidence coverage.</p>
          <EfficiencyChart points={evaluations.efficiency} />
        </section>
        <section className="panel chart-card" style={{ gridColumn: "1 / -1" }}>
          <h2>Completion across sample windows</h2>
          <p className="meta">Six fixture windows. Not a live history.</p>
          <HistoryChart points={evaluations.history} />
        </section>
      </div>
    </div>
  );
}
