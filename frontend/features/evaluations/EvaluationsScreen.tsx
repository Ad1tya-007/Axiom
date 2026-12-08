"use client";

import { PageHeader } from "@/components/ui/PageHeader";
import { BenchmarkTable } from "@/features/evaluations/BenchmarkTable";
import { EvaluationSummary } from "@/features/evaluations/EvaluationSummary";
import { useWorkspace } from "@/lib/workspace";

export function EvaluationsScreen() {
  const { evaluations, loadError } = useWorkspace();

  return (
    <div className="page">
      <div className="stack-lg" style={{ maxWidth: 1120 }}>
        <PageHeader
          title="Evaluations"
          subtitle="Measure research quality and recovery behavior."
        />
        {loadError ? <p className="banner banner-error" role="alert">{loadError}</p> : null}
        <EvaluationSummary />
        <section aria-labelledby="bench-heading">
          <h2 id="bench-heading" className="section-heading" style={{ marginBottom: 8 }}>
            Benchmark questions
          </h2>
          <BenchmarkTable rows={evaluations.benchmarks} />
        </section>
      </div>
    </div>
  );
}
