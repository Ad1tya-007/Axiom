import Link from "next/link";
import { formatDuration, formatPercent } from "@/lib/formatters";
import type { Report, Run } from "@/lib/types";

export function SampleStrip({ runs, reports }: { runs: Run[]; reports: Report[] }) {
  const durations = runs.map((run) => run.durationMs ?? run.liveElapsedMs ?? null).filter((value): value is number => value != null);
  const sorted = [...durations].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const median = sorted.length === 0 ? 0 : sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  const cited = reports.reduce((sum, report) => sum + report.citationCoverage.cited, 0);
  const claims = reports.reduce((sum, report) => sum + report.citationCoverage.claims, 0);

  return (
    <aside className="panel panel-pad" aria-label="Sample summary">
      <p className="sample-pill">Sample data</p>
      <div className="metric-list">
        <div className="metric-row">
          <div>
            <div className="section-heading" style={{ fontSize: 13 }}>Runs this week</div>
            <p className="metric-hint" style={{ textAlign: "left" }}>Fixtures in view</p>
          </div>
          <div className="metric-value">{runs.length}</div>
        </div>
        <div className="metric-row">
          <div>
            <div className="section-heading" style={{ fontSize: 13 }}>Median duration</div>
            <p className="metric-hint" style={{ textAlign: "left" }}>Across the sample</p>
          </div>
          <div className="metric-value">{formatDuration(median)}</div>
        </div>
        <div className="metric-row">
          <div>
            <div className="section-heading" style={{ fontSize: 13 }}>Citation coverage</div>
            <p className="metric-hint" style={{ textAlign: "left" }}>
              {cited} / {claims} claims
            </p>
          </div>
          <div className="metric-value">{formatPercent(cited, claims)}</div>
        </div>
      </div>
      <div style={{ marginTop: 8, paddingTop: 12, borderTop: "1px solid var(--border-subtle)" }}>
        <p className="meta-label">Latest sample evaluation</p>
        <p style={{ margin: "6px 0 0" }}>Task completion 17 / 20</p>
        <Link href="/evaluations" className="meta" style={{ display: "inline-block", marginTop: 6, color: "var(--text-secondary)" }}>
          Open evaluations
        </Link>
      </div>
    </aside>
  );
}
