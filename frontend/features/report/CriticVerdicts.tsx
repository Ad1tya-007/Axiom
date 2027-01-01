"use client";

import type { ReportCritic } from "@/lib/types";

function tone(value: string): "ok" | "warning" | "error" | "info" {
  if (value === "supported" || value === "supports") return "ok";
  if (value === "snippet_only" || value === "unclear") return "warning";
  if (value === "unsupported" || value === "contradicts") return "error";
  return "info";
}

export function CriticVerdicts({
  critic,
  onInspectGap,
}: {
  critic: ReportCritic | null | undefined;
  onInspectGap?: (claim: string, evidenceId: string) => void;
}) {
  if (!critic) return null;
  const counts = critic.verdictCounts;
  return (
    <div className="panel panel-pad critic-card">
      <p className="meta-label">Critic verdicts</p>
      {critic.summary.trim() ? (
        <p className="critic-summary">{critic.summary.trim()}</p>
      ) : null}
      <dl className="provenance-kv critic-counts">
        <dt>Supported</dt>
        <dd>
          <span className={`trace-badge is-${tone("supported")}`}>{counts.supported}</span>
        </dd>
        <dt>Snippet only</dt>
        <dd>
          <span className={`trace-badge is-${tone("snippet_only")}`}>{counts.snippetOnly}</span>
        </dd>
        <dt>Unsupported</dt>
        <dd>
          <span className={`trace-badge is-${tone("unsupported")}`}>{counts.unsupported}</span>
        </dd>
        <dt>Supports</dt>
        <dd>{counts.supports}</dd>
        <dt>Contradicts</dt>
        <dd>{counts.contradicts}</dd>
        <dt>Unclear</dt>
        <dd>{counts.unclear}</dd>
      </dl>
      {critic.gaps.length > 0 ? (
        <ul className="critic-gaps">
          {critic.gaps.map((gap) => (
            <li key={gap.evidenceId}>
              {onInspectGap ? (
                <button
                  type="button"
                  className="critic-gap-btn"
                  onClick={() => onInspectGap(gap.claim, gap.evidenceId)}
                >
                  <span className={`trace-badge is-${tone(gap.semanticSupport)}`}>
                    {gap.semanticSupport}
                  </span>
                  <span>{gap.claim}</span>
                  {gap.sourceTitle ? <span className="meta">{gap.sourceTitle}</span> : null}
                </button>
              ) : (
                <>
                  <span className={`trace-badge is-${tone(gap.semanticSupport)}`}>
                    {gap.semanticSupport}
                  </span>
                  <span>{gap.claim}</span>
                  {gap.sourceTitle ? <span className="meta">{gap.sourceTitle}</span> : null}
                </>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      {critic.issues.length > 0 ? (
        <ul className="critic-issues">
          {critic.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
