"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Waypoints } from "lucide-react";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { PageHeader } from "@/components/ui/PageHeader";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { LineageExplorer } from "@/features/runs/LineageExplorer";
import { compareHref } from "@/lib/run-actions";
import {
  compareReports,
  comparableFollowUps,
  configDiffers,
  criticCount,
  defaultCompareTarget,
  type ComparedClaim,
  type ComparedSource,
} from "@/lib/report-compare";
import {
  budgetLabel,
  depthLabel,
  formatPercent,
} from "@/lib/formatters";
import type { Report, Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const CRITIC_ROWS = [
  { key: "supported", label: "Supported" },
  { key: "snippetOnly", label: "Snippet only" },
  { key: "unsupported", label: "Unsupported" },
  { key: "supports", label: "Supports" },
  { key: "contradicts", label: "Contradicts" },
  { key: "unclear", label: "Unclear" },
] as const;

export function ReportCompare({ runId }: { runId: string }) {
  const searchParams = useSearchParams();
  const requested = searchParams.get("with")?.trim() || "";
  const { getRun, getReport, watchRun, isMissing } = useWorkspace();
  const run = getRun(runId);
  const fallbackOther = run
    ? defaultCompareTarget({
        parentRun: run.parentRun,
        parentRunId: run.parentRunId,
        followUps: run.followUps,
      })
    : null;
  const otherId = requested || fallbackOther || "";

  useEffect(() => watchRun(runId), [runId, watchRun]);
  useEffect(() => {
    if (!otherId) return;
    return watchRun(otherId);
  }, [otherId, watchRun]);

  const other = otherId ? getRun(otherId) : undefined;
  const leftReport = getReport(runId);
  const rightReport = otherId ? getReport(otherId) : undefined;
  const comparison = useMemo(() => {
    if (!leftReport || !rightReport) return null;
    return compareReports(leftReport, rightReport);
  }, [leftReport, rightReport]);
  const [sourceFilter, setSourceFilter] = useState<"all" | "shared" | "unique">("all");

  if (!run) {
    if (!isMissing(runId)) {
      return (
        <div className="page">
          <LoadingSkeleton label="Loading comparison" />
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

  if (!otherId) {
    return (
      <div className="page">
        <EmptyState
          title="Nothing to compare yet"
          body="Comparison needs a parent or follow-up investigation with a finished report."
          action={
            <Link className="btn" href={run.hasReport ? `/runs/${run.id}/report` : `/runs/${run.id}`}>
              Back to this investigation
            </Link>
          }
        />
      </div>
    );
  }

  if (otherId === runId) {
    return (
      <div className="page">
        <ErrorState
          title="Pick two different reports"
          body="Comparison needs another run id in the with query."
          action={
            <Link className="btn" href={`/runs/${run.id}`}>
              Back to the run
            </Link>
          }
        />
      </div>
    );
  }

  if (!other) {
    if (!isMissing(otherId)) {
      return (
        <div className="page">
          <LoadingSkeleton label="Loading comparison" />
        </div>
      );
    }
    return (
      <div className="page">
        <ErrorState
          title="Other run not found"
          body={`The API has no run “${otherId}”.`}
          action={
            <Link className="btn" href={`/runs/${run.id}`}>
              Back to the run
            </Link>
          }
        />
      </div>
    );
  }

  if (!leftReport || !rightReport) {
    const waiting =
      (!leftReport && !isMissing(runId) && run.hasReport) ||
      (!rightReport && !isMissing(otherId) && other.hasReport);
    if (waiting) {
      return (
        <div className="page">
          <LoadingSkeleton label="Loading reports" />
        </div>
      );
    }
    return (
      <div className="page">
        <EmptyState
          title="Both reports need to be ready"
          body="Comparison opens after each investigation has a synthesized report."
          action={
            <div className="compare-empty-actions">
              <Link className="btn" href={`/runs/${run.id}`}>
                Open this run
              </Link>
              <Link className="btn" href={`/runs/${other.id}`}>
                Open the other run
              </Link>
            </div>
          }
        />
      </div>
    );
  }

  const followUpChoices = comparableFollowUps(run.followUps);
  const parentId = run.parentRun?.id ?? run.parentRunId ?? null;

  return (
    <div className="page compare-page">
      <div className="page-wide stack-lg">
      <PageHeader
        eyebrow="Report comparison"
        title="Compare investigations"
        subtitle="Side-by-side view of model, budget, citation coverage, critic counts, sources, and aligned report sections."
        actions={
          <div className="compare-switcher">
          {parentId && parentId !== otherId ? (
            <Link className="btn btn-sm" href={compareHref(run.id, parentId)}>
              Compare with parent
            </Link>
          ) : null}
          {followUpChoices
            .filter((child) => child.id !== otherId)
            .map((child) => (
              <Link key={child.id} className="btn btn-sm" href={compareHref(run.id, child.id)}>
                Compare with follow-up
              </Link>
            ))}
          </div>
        }
      />

      <LineageExplorer
        runId={run.id}
        question={run.question}
        hasReport={run.hasReport}
        parentRun={run.parentRun}
        parentRunId={run.parentRunId}
        followUps={run.followUps}
        followUpContext={run.followUpContext}
        approvalNote={leftReport.approvalAudit?.note}
      />

      <div className="compare-columns">
        <CompareColumn run={run} report={leftReport} sideLabel="This run" />
        <CompareColumn run={other} report={rightReport} sideLabel="Compared run" />
      </div>

      <section className="compare-metrics panel" aria-label="Configuration and coverage">
        <MetricRow
          label="Model"
          left={run.config.model || "—"}
          right={other.config.model || "—"}
          changed={configDiffers(run.config, other.config, "model")}
        />
        <MetricRow
          label="Depth"
          left={depthLabel[run.config.depth]}
          right={depthLabel[other.config.depth]}
          changed={configDiffers(run.config, other.config, "depth")}
        />
        <MetricRow
          label="Budget"
          left={budgetLabel[run.config.budget]}
          right={budgetLabel[other.config.budget]}
          changed={configDiffers(run.config, other.config, "budget")}
        />
        <MetricRow
          label="Citation coverage"
          left={`${formatPercent(leftReport.citationCoverage.cited, leftReport.citationCoverage.claims)} · ${leftReport.citationCoverage.cited}/${leftReport.citationCoverage.claims}`}
          right={`${formatPercent(rightReport.citationCoverage.cited, rightReport.citationCoverage.claims)} · ${rightReport.citationCoverage.cited}/${rightReport.citationCoverage.claims}`}
          changed={
            leftReport.citationCoverage.cited !== rightReport.citationCoverage.cited ||
            leftReport.citationCoverage.claims !== rightReport.citationCoverage.claims
          }
        />
        {CRITIC_ROWS.map((row) => {
          const left = criticCount(leftReport, row.key);
          const right = criticCount(rightReport, row.key);
          return (
            <MetricRow
              key={row.key}
              label={`Critic · ${row.label}`}
              left={left == null ? "—" : String(left)}
              right={right == null ? "—" : String(right)}
              changed={left !== right}
            />
          );
        })}
        <MetricRow
          label="Source overlap"
          left={`${comparison?.sourceOverlap.shared.length ?? 0} shared · ${comparison?.sourceOverlap.leftOnly.length ?? 0} only here`}
          right={`${comparison?.sourceOverlap.shared.length ?? 0} shared · ${comparison?.sourceOverlap.rightOnly.length ?? 0} only here`}
          changed={(comparison?.sourceOverlap.leftOnly.length ?? 0) + (comparison?.sourceOverlap.rightOnly.length ?? 0) > 0}
        />
      </section>

      <section className="compare-sources" aria-labelledby="compare-sources-heading">
        <h2 id="compare-sources-heading">Sources</h2>
        <div className="run-actions" role="group" aria-label="Source overlap filter">
          {(["all", "shared", "unique"] as const).map((value) => (
            <button
              key={value}
              type="button"
              className={`btn btn-sm${sourceFilter === value ? " btn-primary" : ""}`}
              onClick={() => setSourceFilter(value)}
            >
              {value === "all" ? "All sources" : value === "shared" ? "Kept on both sides" : "Only one side"}
            </button>
          ))}
        </div>
        <div className="compare-columns">
          <SourceList
            title="This run"
            shared={sourceFilter === "unique" ? [] : comparison?.sourceOverlap.shared ?? []}
            unique={sourceFilter === "shared" ? [] : comparison?.sourceOverlap.leftOnly ?? []}
          />
          <SourceList
            title="Compared run"
            shared={sourceFilter === "unique" ? [] : comparison?.sourceOverlap.shared ?? []}
            unique={sourceFilter === "shared" ? [] : comparison?.sourceOverlap.rightOnly ?? []}
          />
        </div>
      </section>

      <section className="compare-sections" aria-labelledby="compare-sections-heading">
        <h2 id="compare-sections-heading">Aligned sections</h2>
        <p className="meta">
          Shared claims stay unmarked. A rewritten sentence is labeled as a possible rewrite with an uncertain match, not as a brand-new claim.
        </p>
        {(comparison?.sections ?? []).map((section, index) => (
          <article key={`${section.id}-${index}`} className="compare-section panel">
            <h3>{section.label}</h3>
            <div className="compare-columns">
              <ClaimList
                claims={section.left}
                empty="No matching text on this side."
                runId={run.id}
              />
              <ClaimList
                claims={section.right}
                empty="No matching text on this side."
                runId={other.id}
              />
            </div>
          </article>
        ))}
      </section>
      </div>
    </div>
  );
}

function CompareColumn({
  run,
  report,
  sideLabel,
}: {
  run: Run;
  report: Report;
  sideLabel: string;
}) {
  return (
    <article className="compare-column panel panel-pad">
      <p className="meta-label">{sideLabel}</p>
      <div className="report-kicker-row">
        <StatusBadge status={run.status} />
        {run.config.model ? <span className="report-pill">{run.config.model}</span> : null}
      </div>
      <h2 className="compare-column-title">{report.title}</h2>
      <p className="meta">{run.question}</p>
      <div className="compare-column-links">
        <Link className="btn btn-sm" href={`/runs/${run.id}/report`}>
          Full report
        </Link>
        <Link className="btn btn-sm" href={`/runs/${run.id}`}>
          <Waypoints aria-hidden="true" />
          Execution graph
        </Link>
      </div>
    </article>
  );
}

function MetricRow({
  label,
  left,
  right,
  changed,
}: {
  label: string;
  left: string;
  right: string;
  changed: boolean;
}) {
  return (
    <div className={`compare-metric${changed ? " is-changed" : ""}`}>
      <span className="compare-metric-label">{label}</span>
      <span>
        <span className="compare-metric-side">This run</span>
        {left}
      </span>
      <span>
        <span className="compare-metric-side">Compared run</span>
        {right}
      </span>
    </div>
  );
}

function SourceList({
  title,
  shared,
  unique,
}: {
  title: string;
  shared: ComparedSource[];
  unique: ComparedSource[];
}) {
  return (
    <div className="panel panel-pad">
      <p className="meta-label">{title}</p>
      <ul className="compare-source-list">
        {unique.map((source) => (
          <li key={source.key} className="is-unique">
            <span className="compare-unique-pill">Only this side</span>
            <strong>{source.title}</strong>
            <span className="meta">{source.domain}</span>
          </li>
        ))}
        {shared.map((source) => (
          <li key={source.key}>
            <strong>{source.title}</strong>
            <span className="meta">{source.domain}</span>
          </li>
        ))}
        {unique.length === 0 && shared.length === 0 ? (
          <li className="meta">No sources on this report.</li>
        ) : null}
      </ul>
    </div>
  );
}

function ClaimList({
  claims,
  empty,
  runId,
}: {
  claims: ComparedClaim[];
  empty: string;
  runId: string;
}) {
  if (claims.length === 0) return <p className="meta">{empty}</p>;
  return (
    <ul className="compare-claim-list">
      {claims.map((claim, index) => (
        <li
          key={`${index}-${claim.text}`}
          className={claim.match === "unique" ? "is-unique" : claim.match === "rewritten" ? "is-rewritten" : undefined}
        >
          {claim.match === "unique" ? <span className="compare-unique-pill">Only this side</span> : null}
          {claim.match === "rewritten" ? (
            <span className="compare-unique-pill">Possible rewrite · match uncertain</span>
          ) : null}
          <Link href={`/runs/${runId}/report?claim=${encodeURIComponent(claim.text)}`}>{claim.text}</Link>
          {claim.counterpart ? <span className="meta">Closest other sentence: {claim.counterpart}</span> : null}
        </li>
      ))}
    </ul>
  );
}
