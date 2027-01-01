'use client';

import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Tooltip, TooltipContent, TooltipTrigger } from '@ui-sdk/react/tooltip';
import { BookOpen, Copy, Download, FileText, GitBranch, GitCompare, Printer, RotateCcw, ShieldCheck, Waypoints } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingSkeleton } from '@/components/ui/LoadingSkeleton';
import { StatusBadge } from '@/components/ui/StatusBadge';
import { ClaimInspector } from '@/features/report/ClaimInspector';
import { CriticVerdicts } from '@/features/report/CriticVerdicts';
import { FollowUpComposer } from '@/features/report/FollowUpComposer';
import { InspectableText, ReportSection } from '@/features/report/ReportSection';
import { SharePopover } from '@/features/report/SharePopover';
import { SourceDrawer } from '@/features/report/SourceDrawer';
import { LineageExplorer } from '@/features/runs/LineageExplorer';
import { RunLineage } from '@/features/runs/RunLineage';
import {
  excludedIdsFromTrace,
  extractReportSentences,
  findSentenceByText,
  inspectClaim,
  sentencesMatchingClaim,
} from '@/lib/claim-inspector';
import { formatDate, formatPercent, formatTimestamp } from '@/lib/formatters';
import { downloadRunReport, downloadRunTrace, fetchRunReportMarkdown } from '@/lib/api';
import { compareHref, followUpDraftFromCallout, rerunHref, scrollFollowUpComposerIntoView } from '@/lib/run-actions';
import { shortHash } from '@/lib/trace-format';
import { useWorkspace } from '@/lib/workspace';

function subscribeCompact(onChange: () => void) {
  const media = window.matchMedia('(max-width: 1023px)');
  media.addEventListener('change', onChange);
  return () => media.removeEventListener('change', onChange);
}

export function ReportLayout({ runId }: { runId: string }) {
  const searchParams = useSearchParams();
  const { getRun, getReport, getTrace, announce, watchRun, isMissing } = useWorkspace();
  const run = getRun(runId);
  const report = getReport(runId);
  const trace = getTrace(runId);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [selectedSentence, setSelectedSentence] = useState<string | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [followUpSeed, setFollowUpSeed] = useState<string | null>(null);
  const [followUpNonce, setFollowUpNonce] = useState(0);
  const compact = useSyncExternalStore(
    subscribeCompact,
    () => window.matchMedia('(max-width: 1023px)').matches,
    () => false,
  );
  const requestedClaim = searchParams.get('claim')?.trim() || '';

  useEffect(() => watchRun(runId), [runId, watchRun]);

  const sentences = useMemo(
    () => (report ? extractReportSentences(report) : []),
    [report],
  );
  const excluded = useMemo(() => excludedIdsFromTrace(trace), [trace]);

  useEffect(() => {
    if (!requestedClaim || selectedSentence) return;
    const match = findSentenceByText(sentences, requestedClaim);
    if (!match) return;
    setSelectedSentence(match.text);
    setInspectorOpen(true);
  }, [requestedClaim, selectedSentence, sentences]);

  const openFollowUp = useCallback(
    (kind: 'conflict' | 'limitation', body: string) => {
      if (!run) return;
      setFollowUpSeed(followUpDraftFromCallout(kind, body, run.question));
      setFollowUpNonce((value) => value + 1);
      scrollFollowUpComposerIntoView();
    },
    [run],
  );

  if (!run) {
    if (!isMissing(runId)) {
      return (
        <div className="page">
          <LoadingSkeleton label="Loading report" />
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
  const inspection = selectedSentence
    ? inspectClaim({
        sentence:
          findSentenceByText(sentences, selectedSentence) ?? {
            id: 'selected',
            text: selectedSentence,
            sectionId: 'body',
            sectionLabel: 'Report',
          },
        report,
        excludedSourceIds: excluded.sourceIds,
        excludedEvidenceIds: excluded.evidenceIds,
      })
    : null;

  function inspectSentence(text: string) {
    setSelectedSentence(text);
    setInspectorOpen(true);
  }

  function inspectGap(claim: string) {
    const matches = sentencesMatchingClaim(sentences, claim);
    const best = matches[0];
    if (best) {
      inspectSentence(best.text);
      return;
    }
    inspectSentence(claim);
  }
  const coverage = report.citationCoverage;
  const coverageRatio =
    coverage.claims > 0
      ? Math.min(100, Math.round((coverage.cited / coverage.claims) * 100))
      : 0;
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
        <div className="report-main">
          <header className="report-header">
            <div className="report-kicker-row">
              <StatusBadge status={run.status} />
              <span className="meta">{formatDate(report.generatedAt)}</span>
              {run.config.model ? (
                <span className="report-pill">{run.config.model}</span>
              ) : null}
              <span className="report-pill">
                {report.sources.length}{' '}
                {report.sources.length === 1 ? 'source' : 'sources'}
              </span>
            </div>
            <h1 className="report-title">{report.title}</h1>
            <RunLineage
              runId={run.id}
              hasReport={run.hasReport}
              parentRun={report.parentRun ?? run.parentRun}
              parentRunId={report.parentRunId ?? run.parentRunId}
              followUps={report.followUps ?? run.followUps}
              followUpCount={run.followUpCount}
              followUpContext={report.followUpContext ?? run.followUpContext}
            />
            <LineageExplorer
              runId={run.id}
              question={run.question}
              hasReport={run.hasReport}
              parentRun={report.parentRun ?? run.parentRun}
              parentRunId={report.parentRunId ?? run.parentRunId}
              followUps={report.followUps ?? run.followUps}
              followUpContext={report.followUpContext ?? run.followUpContext}
              approvalNote={report.approvalAudit?.note}
            />
            <div className="report-actions print-hide">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  scrollFollowUpComposerIntoView();
                  const input = document.getElementById('follow-up-question');
                  if (input instanceof HTMLTextAreaElement) input.focus();
                }}>
                <GitBranch aria-hidden="true" />
                Continue / Follow up
              </button>
              <SharePopover runId={run.id} announce={announce} />
              <details className="report-more">
                <summary className="btn">More actions</summary>
                <div className="report-more-menu">
                  <Link className="btn btn-sm" href={`/runs/${run.id}`}>
                    <Waypoints aria-hidden="true" />
                    Execution graph
                  </Link>
                  {(report.parentRun ?? run.parentRun)?.hasReport || report.parentRunId || run.parentRunId ? (
                    <Link
                      className="btn btn-sm"
                      href={compareHref(
                        run.id,
                        (report.parentRun ?? run.parentRun)?.id ?? report.parentRunId ?? run.parentRunId ?? '',
                      )}>
                      <GitCompare aria-hidden="true" />
                      Compare with parent
                    </Link>
                  ) : null}
                  {(report.followUps ?? run.followUps ?? [])
                    .filter((child) => child.hasReport)
                    .slice(0, 1)
                    .map((child) => (
                      <Link key={child.id} className="btn btn-sm" href={compareHref(run.id, child.id)}>
                        <GitCompare aria-hidden="true" />
                        Compare with follow-up
                      </Link>
                    ))}
                  <Link className="btn btn-sm" href={rerunHref(run.id)}>
                    <RotateCcw aria-hidden="true" />
                    Re-run with changes
                  </Link>
                  <Tooltip>
                    <TooltipTrigger
                      className="btn btn-sm"
                      onClick={() => {
                        void fetchRunReportMarkdown(run.id).then(
                          (markdown) => navigator.clipboard.writeText(markdown),
                        ).then(
                          () => announce('Copied resolved Markdown.'),
                          () => announce('Markdown could not be copied.'),
                        );
                      }}>
                      <Copy aria-hidden="true" />
                      Copy Markdown
                    </TooltipTrigger>
                    <TooltipContent>
                      Copies Markdown with numbered citation links and a References footer.
                    </TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger
                      className="btn btn-sm"
                      onClick={() => {
                        void downloadRunReport(run.id).then(
                          () => announce('Downloaded the report.'),
                          () => announce('The report could not be downloaded.'),
                        );
                      }}>
                      <Download aria-hidden="true" />
                      Download Markdown
                    </TooltipTrigger>
                    <TooltipContent>
                      Downloads Markdown with numbered citation links and a References footer.
                    </TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger
                      className="btn btn-sm"
                      onClick={() => window.print()}>
                      <Printer aria-hidden="true" />
                      Print / Export PDF
                    </TooltipTrigger>
                    <TooltipContent>
                      Opens the browser print dialog for a clean PDF export.
                    </TooltipContent>
                  </Tooltip>
                </div>
              </details>
            </div>
          </header>

          <section className="answer-section" aria-labelledby="answer-heading">
            <div className="report-section-label">
              <FileText aria-hidden="true" width={15} height={15} />
              <h2 id="answer-heading">Answer</h2>
            </div>
            <p className="meta claim-inspect-hint">
              Select a sentence to inspect the passages, critic verdict, and approval exclusions behind it. Citation chips still open the source.
            </p>

            {!summaryInBody && report.summary.trim() ? (
              <div className="report-summary">
                <InspectableText
                  text={report.summary}
                  sources={report.sources}
                  onOpen={setSourceId}
                  selectedSentence={selectedSentence}
                  onInspect={inspectSentence}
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
                  onFollowUp={openFollowUp}
                  selectedSentence={selectedSentence}
                  onInspect={inspectSentence}
                />
              ))}
            </div>

            <FollowUpComposer
              key={followUpNonce}
              run={run}
              report={report}
              seedQuestion={followUpSeed}
            />
          </section>

          {report.sources.length > 0 ? (
            <section className="sources-strip" aria-labelledby="sources-strip-heading">
              <div className="report-section-label">
                <BookOpen aria-hidden="true" width={15} height={15} />
                <h2 id="sources-strip-heading">Sources</h2>
                <span className="count-pill">{report.sources.length}</span>
              </div>
              <div className="source-cards-grid">
                {report.sources.map((item, index) => (
                  <button
                    key={item.id}
                    type="button"
                    className="source-card"
                    onClick={() => setSourceId(item.id)}>
                    <span className="source-card-title">{item.title}</span>
                    <span className="source-card-foot">
                      <span className="source-card-domain">
                        <span className="source-monogram" aria-hidden="true">
                          {(item.domain || item.publisher || '?').slice(0, 1).toUpperCase()}
                        </span>
                        <span className="source-domain-text">{item.domain}</span>
                      </span>
                      <span className="source-index">{index + 1}</span>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          ) : null}
        </div>

        <aside className="rail-card" aria-label="Report notes">
          <div className="panel panel-pad">
            <p className="meta-label">On this page</p>
            <nav className="report-outline" aria-label="Outline">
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
              style={{ textAlign: 'left', marginTop: 8 }}>
              {formatPercent(coverage.cited, coverage.claims)}
            </p>
            <div className="coverage-track" aria-hidden="true">
              <div
                className="coverage-fill"
                style={{ width: `${coverageRatio}%` }}
              />
            </div>
            <p className="metric-hint" style={{ textAlign: 'left', marginTop: 6 }}>
              {coverage.cited} cited claims / {coverage.claims} claims in the
              report
            </p>
          </div>

          <ClaimInspector
            inspection={inspection}
            runId={run.id}
            open={inspectorOpen}
            onOpenChange={setInspectorOpen}
            onOpenSource={setSourceId}
            compact={compact}
          />

          <CriticVerdicts critic={report.critic} onInspectGap={inspectGap} />

          <div className="panel panel-pad provenance-card">
            <div className="provenance-card-head">
              <ShieldCheck aria-hidden="true" width={14} height={14} />
              <p className="meta-label" style={{ margin: 0 }}>
                Approval record
              </p>
            </div>
            {report.approvalAudit ? (
              <dl className="provenance-kv">
                {report.approvalAudit.snapshotHash ? (
                  <>
                    <dt>Snapshot</dt>
                    <dd>
                      <code
                        className="trace-hash"
                        title={report.approvalAudit.snapshotHash}>
                        {shortHash(report.approvalAudit.snapshotHash)}
                      </code>
                    </dd>
                  </>
                ) : null}
                {report.approvalAudit.resolvedAt ? (
                  <>
                    <dt>Approved</dt>
                    <dd>{formatTimestamp(report.approvalAudit.resolvedAt)}</dd>
                  </>
                ) : null}
                {report.approvalAudit.excludedSourceCount > 0 ? (
                  <>
                    <dt>Excluded</dt>
                    <dd>
                      <span className="trace-badge is-warning">
                        {report.approvalAudit.excludedSourceCount}{' '}
                        {report.approvalAudit.excludedSourceCount === 1
                          ? 'source'
                          : 'sources'}
                      </span>
                    </dd>
                  </>
                ) : null}
              </dl>
            ) : (
              <p className="meta" style={{ margin: '8px 0 0' }}>
                Auto-approved or unpinned synthesis.
              </p>
            )}
            {report.approvalAudit?.note?.trim() ? (
              <p className="provenance-note">
                <span className="meta-label">Guidance</span>
                <span>{report.approvalAudit.note.trim()}</span>
              </p>
            ) : null}
            {(report.approvalAudit?.excludedEvidenceCount ?? 0) > 0 ||
            excluded.evidenceIds.size > 0 ? (
              <p className="meta">
                Approval excluded{' '}
                {report.approvalAudit?.excludedEvidenceCount ?? excluded.evidenceIds.size}{' '}
                {(report.approvalAudit?.excludedEvidenceCount ?? excluded.evidenceIds.size) === 1
                  ? 'passage'
                  : 'passages'}
                . Inspected claims mark those passages when the stored trace still names them.
              </p>
            ) : null}
            <Link className="btn btn-sm print-hide" href={`/runs/${run.id}`}>
              Open recovery timeline
            </Link>
            <button
              type="button"
              className="btn btn-sm provenance-download-btn print-hide"
              onClick={() => {
                void downloadRunTrace(run.id).then(
                  () => announce('Downloaded the execution trace.'),
                  () => announce('The execution trace could not be downloaded.'),
                );
              }}>
              <Download aria-hidden="true" width={13} height={13} />
              Download run log
            </button>
          </div>

          <div className="panel panel-pad">
            <p className="meta-label">All sources ({report.sources.length})</p>
            <ul className="rail-sources-list">
              {report.sources.map((item, index) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => setSourceId(item.id)}
                    id={`source-${item.id}`}
                    className="rail-source-btn">
                    <span className="source-index">{index + 1}</span>
                    <span className="rail-source-copy">
                      <span className="rail-source-title">{item.title}</span>
                      <span className="meta">{item.domain}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </article>

      <SourceDrawer
        runId={run.id}
        source={source}
        onOpenChange={(open) => !open && setSourceId(null)}
      />
    </div>
  );
}
