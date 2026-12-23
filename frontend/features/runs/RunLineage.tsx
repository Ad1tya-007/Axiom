import Link from "next/link";
import { GitBranch, GitCompare, CornerDownRight } from "lucide-react";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { compareHref } from "@/lib/run-actions";
import type { FollowUpContext, RunLineageRef } from "@/lib/types";

function lineageHref(item: RunLineageRef): string {
  return item.hasReport ? `/runs/${item.id}/report` : `/runs/${item.id}`;
}

export function RunLineage({
  runId,
  hasReport,
  parentRun,
  parentRunId,
  followUps,
  followUpCount,
  followUpContext,
}: {
  runId?: string;
  hasReport?: boolean;
  parentRun?: RunLineageRef;
  parentRunId?: string | null;
  followUps?: RunLineageRef[];
  followUpCount?: number;
  followUpContext?: FollowUpContext;
}) {
  const children = followUps ?? [];
  const childCount = followUpCount ?? children.length;
  const hasParent = Boolean(parentRun || parentRunId);
  if (!hasParent && childCount === 0 && !followUpContext) return null;

  const parentId = parentRun?.id ?? parentRunId ?? null;
  const canCompareParent = Boolean(runId && hasReport && parentId && (parentRun?.hasReport ?? true));

  return (
    <section className="run-lineage" aria-label="Investigation lineage">
      <div className="run-lineage-head">
        <GitBranch aria-hidden="true" width={14} height={14} />
        <p className="meta-label" style={{ margin: 0 }}>
          Lineage
        </p>
      </div>

      {hasParent ? (
        <p className="run-lineage-parent">
          <CornerDownRight aria-hidden="true" width={13} height={13} />
          <span>Follow-up of </span>
          {parentRun ? (
            <Link href={lineageHref(parentRun)}>{parentRun.question}</Link>
          ) : (
            <Link href={`/runs/${parentRunId}`}>parent run</Link>
          )}
          {canCompareParent && parentId && runId ? (
            <Link className="btn btn-sm run-lineage-compare" href={compareHref(runId, parentId)}>
              <GitCompare aria-hidden="true" width={13} height={13} />
              Compare with parent
            </Link>
          ) : null}
        </p>
      ) : null}

      {followUpContext?.parentSummary ? (
        <p className="run-lineage-seed meta">{followUpContext.parentSummary}</p>
      ) : null}

      {childCount > 0 ? (
        <div className="run-lineage-children">
          <p className="meta">
            {childCount} follow-up {childCount === 1 ? "investigation" : "investigations"}
          </p>
          {children.length > 0 ? (
            <ul>
              {children.map((child) => (
                <li key={child.id}>
                  <Link href={lineageHref(child)}>{child.question}</Link>
                  <StatusBadge status={child.status} />
                  {runId && hasReport && child.hasReport ? (
                    <Link className="btn btn-sm run-lineage-compare" href={compareHref(runId, child.id)}>
                      <GitCompare aria-hidden="true" width={13} height={13} />
                      Compare with follow-up
                    </Link>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
