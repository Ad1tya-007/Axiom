import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { formatDuration, formatPercent } from "@/lib/formatters";
import type { Report, Run } from "@/lib/types";

export function SampleStrip({ runs, reports }: { runs: Run[]; reports: Report[] }) {
  const durations = runs
    .map((run) => run.durationMs ?? run.liveElapsedMs ?? null)
    .filter((value): value is number => value != null);
  const sorted = [...durations].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const median =
    sorted.length === 0 ? 0 : sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  const cited = reports.reduce((sum, report) => sum + report.citationCoverage.cited, 0);
  const claims = reports.reduce((sum, report) => sum + report.citationCoverage.claims, 0);

  return (
    <aside className="summary-strip" aria-label="Recent summary">
      <div className="summary-stat panel">
        <span className="meta-label">Runs in view</span>
        <strong className="summary-value">{runs.length}</strong>
        <span className="summary-hint">Returned by the API</span>
      </div>
      <div className="summary-stat panel">
        <span className="meta-label">Median duration</span>
        <strong className="summary-value">{formatDuration(median)}</strong>
        <span className="summary-hint">Across recent runs</span>
      </div>
      <div className="summary-stat panel">
        <span className="meta-label">Citation coverage</span>
        <strong className="summary-value">{formatPercent(cited, claims)}</strong>
        <span className="summary-hint">
          {cited} / {claims} claims
        </span>
      </div>
      <Link href="/evaluations" className="summary-stat summary-stat-link panel">
        <span className="meta-label">Evaluations</span>
        <span className="summary-link-row">
          <span>Benchmark suite</span>
          <ArrowUpRight aria-hidden="true" width={15} height={15} />
        </span>
        <span className="summary-hint">Precision & fault recovery</span>
      </Link>
    </aside>
  );
}
