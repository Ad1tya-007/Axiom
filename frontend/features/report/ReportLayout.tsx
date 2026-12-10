'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Tooltip, TooltipContent, TooltipTrigger } from '@ui-sdk/react/tooltip';
import { Download } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { StatusBadge } from '@/components/ui/StatusBadge';
import { ReportSection } from '@/features/report/ReportSection';
import { RichText } from '@/features/report/CitationChip';
import { SourceDrawer } from '@/features/report/SourceDrawer';
import { formatDate, formatPercent } from '@/lib/formatters';
import { downloadRunReport } from '@/lib/api';
import { useWorkspace } from '@/lib/workspace';

export function ReportLayout({ runId }: { runId: string }) {
  const { getRun, getReport, announce, watchRun, isMissing } = useWorkspace();
  const run = getRun(runId);
  const report = getReport(runId);
  const [sourceId, setSourceId] = useState<string | null>(null);

  useEffect(() => watchRun(runId), [runId, watchRun]);

  if (!run) {
    if (!isMissing(runId)) {
      return (
        <div className="page">
          <p className="meta">Loading report…</p>
        </div>
      );
    }
    return (
      <div className="page">
        <ErrorState
          title="Run not found"
          body={`The API has no run “${runId}”.`}
          action={
            <Link className="btn" href="/runs">
              Back to runs
            </Link>
          }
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
            run.status === 'failed'
              ? 'This run failed before synthesis, so there is no report to read.'
              : 'Synthesis has not produced a report for this run. The execution view still has the graph and the activity log.'
          }
          action={
            <Link className="btn" href={`/runs/${run.id}`}>
              Back to the run
            </Link>
          }
        />
      </div>
    );
  }

  const source = report.sources.find((item) => item.id === sourceId) ?? null;
  const coverage = report.citationCoverage;
  const summaryInBody =
    Boolean(report.summary.trim()) &&
    report.blocks.some(
      (block) =>
        (block.type === 'heading' && block.id === 'summary') ||
        (block.type === 'paragraph' && block.text.trim() === report.summary.trim()),
    );

  return (
    <div className="page">
      <article className="report-shell">
        <div>
          <header>
            <p className="sample-pill">Report</p>
            <h1 className="report-title">{report.title}</h1>
            <div className="run-meta">
              <StatusBadge status={run.status} />
              <span className="meta">{formatDate(report.generatedAt)}</span>
              {run.config.model ? (
                <span className="meta">{run.config.model}</span>
              ) : null}
              <span className="meta">{report.sources.length} sources</span>
              <span className="meta">
                Citation coverage{' '}
                {formatPercent(coverage.cited, coverage.claims)} (
                {coverage.cited}/{coverage.claims})
              </span>
              <Tooltip>
                <TooltipTrigger
                  className="btn"
                  onClick={() => {
                    void downloadRunReport(run.id).then(
                      () => announce('Downloaded the report.'),
                      () => announce('The report could not be downloaded.'),
                    );
                  }}>
                  <Download aria-hidden="true" width={14} height={14} />
                  Download Markdown
                </TooltipTrigger>
                <TooltipContent>
                  Downloads the stored Markdown report.
                </TooltipContent>
              </Tooltip>
            </div>
          </header>
          {!summaryInBody && report.summary.trim() ? (
            <div className="report-summary">
              <RichText
                text={report.summary}
                sources={report.sources}
                onOpen={setSourceId}
              />
            </div>
          ) : null}
          <div className="report-body">
            {report.blocks.map((block, index) => (
              <ReportSection
                key={
                  block.type === 'heading'
                    ? block.id || `heading-${index}`
                    : `${block.type}-${index}`
                }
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
                <a key={item.id} href={`#${item.id}`}>
                  {item.label}
                </a>
              ))}
            </nav>
          </div>
          <div className="panel panel-pad">
            <p className="meta-label">Citation coverage</p>
            <p
              className="metric-value"
              style={{ textAlign: 'left', marginTop: 6 }}>
              {formatPercent(coverage.cited, coverage.claims)}
            </p>
            <p className="metric-hint" style={{ textAlign: 'left' }}>
              {coverage.cited} cited claims / {coverage.claims} claims in the
              report
            </p>
          </div>
          <div className="panel panel-pad">
            <p className="meta-label">Sources</p>
            <ul style={{ listStyle: 'none', margin: '8px 0 0', padding: 0 }}>
              {report.sources.map((item, index) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => setSourceId(item.id)}
                    id={`source-${item.id}`}
                    style={{
                      display: 'block',
                      width: '100%',
                      textAlign: 'left',
                      background: 'none',
                      border: 0,
                      color: 'inherit',
                      padding: '8px 0',
                      borderTop:
                        index === 0 ? 'none' : '1px solid var(--border-subtle)',
                    }}>
                    <span className="meta">{index + 1}</span>
                    <span
                      style={{
                        display: 'block',
                        fontSize: 13,
                        lineHeight: 1.35,
                      }}>
                      {item.title}
                    </span>
                    <span className="meta">{item.domain}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </article>
      <SourceDrawer
        source={source}
        onOpenChange={(open) => !open && setSourceId(null)}
      />
    </div>
  );
}
