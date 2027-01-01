"use client";

import Link from "next/link";
import { GitCompare } from "lucide-react";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { compareHref } from "@/lib/run-actions";
import type { FollowUpContext, RunLineageRef } from "@/lib/types";

function lineageHref(item: RunLineageRef): string {
  return item.hasReport ? `/runs/${item.id}/report` : `/runs/${item.id}`;
}

export function LineageExplorer({
  runId,
  question,
  hasReport,
  parentRun,
  parentRunId,
  followUps,
  followUpContext,
  approvalNote,
}: {
  runId: string;
  question: string;
  hasReport?: boolean;
  parentRun?: RunLineageRef;
  parentRunId?: string | null;
  followUps?: RunLineageRef[];
  followUpContext?: FollowUpContext;
  approvalNote?: string;
}) {
  const parentId = parentRun?.id ?? parentRunId ?? null;
  const children = followUps ?? [];
  if (!parentId && children.length === 0 && !followUpContext) return null;

  const family = [
    parentRun
      ? parentRun
      : parentId
        ? {
            id: parentId,
            question: followUpContext?.parentQuestion || "Parent investigation",
            status: "completed" as const,
            hasReport: true,
            createdAt: null,
            completedAt: null,
            config: {},
          }
        : null,
    {
      id: runId,
      question,
      status: "completed" as const,
      hasReport: Boolean(hasReport),
      createdAt: null,
      completedAt: null,
      config: {},
    },
    ...children,
  ].filter((item): item is RunLineageRef => Boolean(item));

  return (
    <section className="lineage-explorer" aria-label="Investigation lineage explorer">
      <p className="meta-label">Investigation family</p>
      <ol className="lineage-explorer-family">
        {family.map((item) => (
          <li key={item.id} className={item.id === runId ? "is-current" : undefined}>
            <Link href={item.id === runId ? (hasReport ? `/runs/${runId}/report` : `/runs/${runId}`) : lineageHref(item)}>
              {item.question}
            </Link>
            {item.id !== runId ? <StatusBadge status={item.status} /> : <span className="meta">This investigation</span>}
            {hasReport && item.hasReport && item.id !== runId ? (
              <Link className="btn btn-sm" href={compareHref(runId, item.id)}>
                <GitCompare aria-hidden="true" width={13} height={13} />
                Explore changes
              </Link>
            ) : null}
          </li>
        ))}
      </ol>
      {followUpContext?.parentSummary ? (
        <p className="meta">{followUpContext.parentSummary}</p>
      ) : null}
      {approvalNote?.trim() ? (
        <p className="meta">Approval note that steered synthesis: {approvalNote.trim()}</p>
      ) : null}
    </section>
  );
}
