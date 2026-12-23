"use client";

import Link from "next/link";
import { AlertCircle, ArrowRight, ClipboardCheck, ListChecks } from "lucide-react";
import { formatTimestamp } from "@/lib/formatters";
import type { Run } from "@/lib/types";
import { pendingReviewGateInfo, runReviewHref } from "@/lib/workspace-inbox";

const MAX_INLINE_REVIEWS = 4;

export function ApprovalInbox({
  runs,
  totalCount,
}: {
  runs: Run[];
  totalCount: number;
}) {
  if (runs.length === 0) return null;

  const visible = runs.slice(0, MAX_INLINE_REVIEWS);
  const count = Math.max(totalCount, runs.length);
  const remaining = Math.max(0, count - visible.length);

  return (
    <section
      className="approval-inbox panel"
      aria-labelledby="approval-inbox-heading"
    >
      <div className="approval-inbox-head">
        <div className="approval-inbox-title-row">
          <span className="approval-inbox-icon" aria-hidden="true">
            <AlertCircle width={16} height={16} />
          </span>
          <div>
            <div className="approval-inbox-heading-row">
              <h2 id="approval-inbox-heading" className="approval-inbox-heading">
                Needs your review
              </h2>
              <span className="approval-inbox-count">
                {count} {count === 1 ? "run" : "runs"}
              </span>
            </div>
            <p className="approval-inbox-sub">
              Paused at a human approval gate. Approve the plan or triage collected evidence to continue synthesis.
            </p>
          </div>
        </div>
        <Link href="/runs?status=awaiting_review" className="inline-link">
          View awaiting runs
          <ArrowRight aria-hidden="true" width={13} height={13} />
        </Link>
      </div>

      <ul className="approval-inbox-list">
        {visible.map((run) => {
          const gate = pendingReviewGateInfo(run);
          const GateIcon = gate.gate === "plan" ? ListChecks : ClipboardCheck;
          const reviewHref = runReviewHref(run.id);
          return (
            <li key={run.id} className="approval-inbox-item">
              <div className="approval-inbox-item-copy">
                <div className="approval-inbox-item-meta">
                  <span className={`inbox-gate-pill inbox-gate-${gate.gate}`}>
                    <GateIcon aria-hidden="true" width={12} height={12} />
                    {gate.badgeLabel}
                  </span>
                  {gate.gate === "evidence" ? (
                    <span className="meta">
                      {run.sourceCount} {run.sourceCount === 1 ? "source" : "sources"}
                    </span>
                  ) : null}
                  {run.config?.model ? (
                    <span className="meta inbox-model-tag">{run.config.model}</span>
                  ) : null}
                  <span className="meta">Updated {formatTimestamp(run.updatedAt)}</span>
                </div>
                <Link href={reviewHref} className="approval-inbox-question">
                  {run.question}
                </Link>
              </div>
              <Link
                href={reviewHref}
                className="btn btn-primary approval-inbox-action"
              >
                {gate.actionLabel}
                <ArrowRight aria-hidden="true" width={13} height={13} />
              </Link>
            </li>
          );
        })}
      </ul>

      {remaining > 0 ? (
        <div className="approval-inbox-foot">
          <Link href="/runs?status=awaiting_review" className="inline-link">
            +{remaining} more {remaining === 1 ? "run" : "runs"} awaiting review
            <ArrowRight aria-hidden="true" width={13} height={13} />
          </Link>
        </div>
      ) : null}
    </section>
  );
}
