"use client";

import { useState } from "react";
import Link from "next/link";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import { Download } from "lucide-react";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ReportSection } from "@/features/report/ReportSection";
import { SourceDrawer } from "@/features/report/SourceDrawer";
import { formatDate, formatPercent } from "@/lib/formatters";
import { downloadReport } from "@/lib/markdown";
import { useWorkspace } from "@/lib/workspace";

export function ReportLayout({ runId }: { runId: string }) {
  const { getRun, getReport, announce } = useWorkspace();
  const run = getRun(runId);
  const report = getReport(runId);
  const [sourceId, setSourceId] = useState<string | null>(null);

  if (!run) {
    return (
      <div className="page">
        <ErrorState
          title="Run not in the sample"
          body={`No fixture uses the id “${runId}”.`}
          action={<Link className="btn" href="/runs">Back to runs</Link>}
        />
      </div>
    );
  }

  if (!report) {
    return (
      <div className="page">
        <EmptyState
          title="No report yet"
          body={
            run.status === "failed"
              ? "This sample run failed before synthesis, so there is no report to read."
              : "Synthesis has not produced a report for this run. The execution view still has the graph and the activity log."
          }
          action={<Link className="btn" href={`/runs/${run.id}`}>Back to the run</Link>}
        />
      </div>
    );
  }

  const source = report.sources.find((item) => item.id === sourceId) ?? null;
  const coverage = report.citationCoverage;

  return (
    <div className="page">
      <article className="report-shell">
        <div>
          <header>
            <p className="sample-pill">Sample report</p>
            <h1 className="report-title">{report.title}</h1>
            <div className="run-meta">
              <StatusBadge status={run.status} />
              <span className="meta">{formatDate(report.generatedAt)}</span>
              <span className="meta">{report.sources.length} sources</span>
              <span className="meta">
                Citation coverage {formatPercent(coverage.cited, coverage.claims)} ({coverage.cited}/{coverage.claims})
              </span>
              <Tooltip>
                <TooltipTrigger
                  className="btn"
                  onClick={() => {
                    downloadReport(report);
                    announce("Downloaded the sample Markdown.");
                  }}
                >
                  <Download aria-hidden="true" width={14} height={14} />
                  Download Markdown
                </TooltipTrigger>
                <TooltipContent>Downloads the fixture report as Markdown. It is not a live export.</TooltipContent>
              </Tooltip>
            </div>
          </header>
          <p className="report-summary">{report.summary}</p>
          <div className="report-body">
            {report.blocks.map((block, index) => (
              <ReportSection
                key={block.type === "heading" ? block.id : `${block.type}-${index}`}
                block={block}
                sources={report.sources}
                onOpen={setSourceId}
              />
            ))}
          </div>
        </div>
        <aside className="rail-card" aria-label="Report notes">
          <div className="panel panel-pad">
            <p className="meta-label">Outline</p>
            <nav className="outline" aria-label="Outline">
              {report.outline.map((item) => (
                <a key={item.id} href={`#${item.id}`}>{item.label}</a>
              ))}
            </nav>
          </div>
          <div className="panel panel-pad">
            <p className="meta-label">Citation coverage</p>
            <p className="metric-value" style={{ textAlign: "left", marginTop: 6 }}>
              {formatPercent(coverage.cited, coverage.claims)}
            </p>
            <p className="metric-hint" style={{ textAlign: "left" }}>
              {coverage.cited} cited claims / {coverage.claims} claims in the sample
            </p>
          </div>
          <div className="panel panel-pad">
            <p className="meta-label">Sources</p>
            <ul style={{ listStyle: "none", margin: "8px 0 0", padding: 0 }}>
              {report.sources.map((item, index) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => setSourceId(item.id)}
                    id={`source-${item.id}`}
                    style={{
                      display: "block",
                      width: "100%",
                      textAlign: "left",
                      background: "none",
                      border: 0,
                      color: "inherit",
                      padding: "8px 0",
                      borderTop: index === 0 ? "none" : "1px solid var(--border-subtle)",
                    }}
                  >
                    <span className="meta">{index + 1}</span>
                    <span style={{ display: "block", fontSize: 13, lineHeight: 1.35 }}>{item.title}</span>
                    <span className="meta">{item.domain}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </article>
      <SourceDrawer source={source} onOpenChange={(open) => !open && setSourceId(null)} />
    </div>
  );
}
