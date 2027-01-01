"use client";

import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BookOpen, Copy, Download, FileText, Printer, ShieldCheck } from "lucide-react";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { PublicShell } from "@/components/shell/PublicShell";
import { ClaimInspector } from "@/features/report/ClaimInspector";
import { CriticVerdicts } from "@/features/report/CriticVerdicts";
import { InspectableText, ReportSection } from "@/features/report/ReportSection";
import { SourceDrawer } from "@/features/report/SourceDrawer";
import {
  extractReportSentences,
  findSentenceByText,
  inspectClaim,
  sentencesMatchingClaim,
} from "@/lib/claim-inspector";
import {
  ApiError,
  downloadSharedReport,
  fetchSharedReportMarkdown,
  getSharedReport,
} from "@/lib/api";
import { formatDate, formatPercent, formatTimestamp } from "@/lib/formatters";
import { shortHash } from "@/lib/trace-format";
import type { SharedReport } from "@/lib/types";

function subscribeCompact(onChange: () => void) {
  const media = window.matchMedia("(max-width: 1023px)");
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

export function SharedReportView({ token }: { token: string }) {
  const searchParams = useSearchParams();
  const [report, setReport] = useState<SharedReport | null>(null);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [selectedSentence, setSelectedSentence] = useState<string | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const compact = useSyncExternalStore(
    subscribeCompact,
    () => window.matchMedia("(max-width: 1023px)").matches,
    () => false,
  );
  const requestedClaim = searchParams.get("claim")?.trim() || "";

  useEffect(() => {
    let cancelled = false;
    void getSharedReport(token).then(
      (payload) => {
        if (!cancelled) {
          setReport(payload);
          setLoading(false);
        }
      },
      (caught: unknown) => {
        if (cancelled) return;
        const missing = caught instanceof ApiError && caught.status === 404;
        setError(
          missing
            ? "This shared report link is invalid or has been revoked."
            : "The shared report could not be loaded.",
        );
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [token]);

  const sentences = useMemo(
    () => (report ? extractReportSentences(report) : []),
    [report],
  );

  useEffect(() => {
    if (!requestedClaim || selectedSentence) return;
    const match = findSentenceByText(sentences, requestedClaim);
    if (!match) return;
    setSelectedSentence(match.text);
    setInspectorOpen(true);
  }, [requestedClaim, selectedSentence, sentences]);

  async function copyMarkdown() {
    try {
      const markdown = await fetchSharedReportMarkdown(token);
      await navigator.clipboard.writeText(markdown);
      setNotice("Copied resolved Markdown.");
    } catch {
      setNotice("Markdown could not be copied.");
    }
  }

  if (loading) {
    return (
      <PublicShell>
        <div className="page">
          <LoadingSkeleton label="Loading shared report" />
        </div>
      </PublicShell>
    );
  }

  if (!report) {
    return (
      <PublicShell>
        <div className="page">
          <ErrorState
            title="Shared report unavailable"
            body={error || "This shared report link is invalid or has been revoked."}
            action={
              <div className="share-recovery-actions">
                <Link className="btn btn-primary" href="/">
                  Back to Axiom
                </Link>
                <Link className="btn" href="/pricing">
                  See pricing
                </Link>
              </div>
            }
          />
        </div>
      </PublicShell>
    );
  }

  const source = report.sources.find((item) => item.id === sourceId) ?? null;
  const inspection = selectedSentence
    ? inspectClaim({
        sentence:
          findSentenceByText(sentences, selectedSentence) ?? {
            id: "selected",
            text: selectedSentence,
            sectionId: "body",
            sectionLabel: "Report",
          },
        report,
      })
    : null;

  function inspectSentence(text: string) {
    setSelectedSentence(text);
    setInspectorOpen(true);
  }

  function inspectGap(claim: string) {
    const matches = sentencesMatchingClaim(sentences, claim);
    inspectSentence(matches[0]?.text ?? claim);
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
        (block.type === "heading" && block.id === "summary") ||
        (block.type === "paragraph" && block.text.trim() === report.summary.trim()),
    );

  return (
    <PublicShell>
      <div className="page">
        <article className="report-shell">
          <div className="report-main">
            <header className="report-header">
              <div className="report-kicker-row">
                <span className="report-pill">Read-only share</span>
                <span className="meta">{formatDate(report.generatedAt)}</span>
                {report.model ? <span className="report-pill">{report.model}</span> : null}
                <span className="report-pill">
                  {report.sources.length}{" "}
                  {report.sources.length === 1 ? "source" : "sources"}
                </span>
              </div>
              <h1 className="report-title">{report.title}</h1>
              {report.question && report.question.trim() !== report.title.trim() ? (
                <p className="share-question">{report.question}</p>
              ) : null}
              <div className="report-actions print-hide">
                <details className="report-more">
                  <summary className="btn">More actions</summary>
                  <div className="report-more-menu">
                    <button type="button" className="btn btn-sm" onClick={() => void copyMarkdown()}>
                      <Copy aria-hidden="true" />
                      Copy Markdown
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        void downloadSharedReport(token).then(
                          () => setNotice("Downloaded the report."),
                          () => setNotice("The report could not be downloaded."),
                        );
                      }}>
                      <Download aria-hidden="true" />
                      Download Markdown
                    </button>
                    <button type="button" className="btn btn-sm" onClick={() => window.print()}>
                      <Printer aria-hidden="true" />
                      Print / Export PDF
                    </button>
                  </div>
                </details>
              </div>
              {notice ? <p className="meta share-notice">{notice}</p> : null}
            </header>

            <section className="answer-section" aria-labelledby="answer-heading">
              <div className="report-section-label">
                <FileText aria-hidden="true" width={15} height={15} />
                <h2 id="answer-heading">Answer</h2>
              </div>
              <p className="meta claim-inspect-hint">
                Select a sentence to inspect the passages and critic verdict behind it. Citation chips still open the source.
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
                      block.type === "heading"
                        ? block.id || `heading-${index}`
                        : `${block.type}-${index}`
                    }
                    block={block}
                    sources={report.sources}
                    onOpen={setSourceId}
                    selectedSentence={selectedSentence}
                    onInspect={inspectSentence}
                  />
                ))}
              </div>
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
                            {(item.domain || item.publisher || "?").slice(0, 1).toUpperCase()}
                          </span>
                          <span className="source-domain-text">{item.domain}</span>
                        </span>
                        <span className="source-index">{index + 1}</span>
                      </span>
                    </button>
                  ))}
                </div>
              </section>
            ) : (
              <EmptyState title="No sources" body="This shared report has no cited sources." />
            )}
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
              <p className="metric-value" style={{ textAlign: "left", marginTop: 8 }}>
                {formatPercent(coverage.cited, coverage.claims)}
              </p>
              <div className="coverage-track" aria-hidden="true">
                <div className="coverage-fill" style={{ width: `${coverageRatio}%` }} />
              </div>
              <p className="metric-hint" style={{ textAlign: "left", marginTop: 6 }}>
                {coverage.cited} cited claims / {coverage.claims} claims in the report
              </p>
            </div>

            <ClaimInspector
              inspection={inspection}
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
                        <code className="trace-hash" title={report.approvalAudit.snapshotHash}>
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
                          {report.approvalAudit.excludedSourceCount}{" "}
                          {report.approvalAudit.excludedSourceCount === 1
                            ? "source"
                            : "sources"}
                        </span>
                      </dd>
                    </>
                  ) : null}
                </dl>
              ) : (
                <p className="meta" style={{ margin: "8px 0 0" }}>
                  Auto-approved or unpinned synthesis.
                </p>
              )}
              {report.approvalAudit?.note?.trim() ? (
                <p className="provenance-note">
                  <span className="meta-label">Guidance</span>
                  <span>{report.approvalAudit.note.trim()}</span>
                </p>
              ) : null}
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
          source={source}
          onOpenChange={(open) => !open && setSourceId(null)}
        />
      </div>
    </PublicShell>
  );
}
