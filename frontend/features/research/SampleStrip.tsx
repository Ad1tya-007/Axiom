"use client";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { formatDuration, formatPercent } from "@/lib/formatters";
import type { Report, Run, RunsSummary } from "@/lib/types";
import { resolveSampleStripStats } from "@/lib/workspace-inbox";

export function SampleStrip({
  runs,
  reports,
  summary = null,
}: {
  runs: Run[];
  reports: Report[];
  summary?: RunsSummary | null;
}) {
  const { isAdmin } = useAuth();
  const stats = resolveSampleStripStats({ runs, reports, summary });
  const coverageText =
    stats.claims > 0 ? formatPercent(stats.cited, stats.claims) : "—";
  const coverageHint =
    stats.claims > 0
      ? `${stats.cited} / ${stats.claims} claims${
          stats.reportCount > 0
            ? ` · ${stats.reportCount} ${stats.reportCount === 1 ? "report" : "reports"}`
            : ""
        }`
      : "No completed reports yet";

  return (
    <aside className="summary-strip" aria-label="Workspace summary">
      <div className="summary-stat panel">
        <span className="meta-label">{stats.hasSummary ? "Total runs" : "Runs in view"}</span>
        <strong className="summary-value">{stats.totalRuns}</strong>
        <span className="summary-hint">
          {stats.hasSummary
            ? `${stats.completedRuns} completed`
            : "Returned by the API"}
        </span>
      </div>
      <div className="summary-stat panel">
        <span className="meta-label">Median duration</span>
        <strong className="summary-value">
          {stats.medianDurationMs != null ? formatDuration(stats.medianDurationMs) : "—"}
        </strong>
        <span className="summary-hint">
          {stats.hasSummary ? "Across completed runs" : "Across recent runs"}
        </span>
      </div>
      <div className="summary-stat panel">
        <span className="meta-label">Citation coverage</span>
        <strong className="summary-value">{coverageText}</strong>
        <span className="summary-hint">{coverageHint}</span>
      </div>
      {isAdmin ? (
        <Link href="/evaluations" className="summary-stat summary-stat-link panel">
          <span className="meta-label">Evaluations</span>
          <span className="summary-link-row">
            <span>Benchmark suite</span>
            <ArrowUpRight aria-hidden="true" width={15} height={15} />
          </span>
          <span className="summary-hint">Precision & fault recovery</span>
        </Link>
      ) : stats.pendingReviewCount > 0 ? (
        <Link
          href="/runs?status=awaiting_review"
          className="summary-stat summary-stat-link panel"
        >
          <span className="meta-label">Needs review</span>
          <span className="summary-link-row">
            <span>
              {stats.pendingReviewCount}{" "}
              {stats.pendingReviewCount === 1 ? "run waiting" : "runs waiting"}
            </span>
            <ArrowUpRight aria-hidden="true" width={15} height={15} />
          </span>
          <span className="summary-hint">Plan & evidence gates</span>
        </Link>
      ) : (
        <Link href="/runs" className="summary-stat summary-stat-link panel">
          <span className="meta-label">Run history</span>
          <span className="summary-link-row">
            <span>
              {stats.completedRuns > 0
                ? `${stats.completedRuns} completed`
                : "Browse runs"}
            </span>
            <ArrowUpRight aria-hidden="true" width={15} height={15} />
          </span>
          <span className="summary-hint">Execution graphs & reports</span>
        </Link>
      )}
    </aside>
  );
}
