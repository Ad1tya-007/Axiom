"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ApprovalPanel } from "@/features/graph/ApprovalPanel";
import { PlanApprovalPanel } from "@/features/graph/PlanApprovalPanel";
import { formatConfig } from "@/lib/formatters";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";
import { isPendingApprovalRun, pendingReviewGateInfo } from "@/lib/workspace-inbox";

export function ReviewWorkspace({ runId }: { runId: string }) {
  const router = useRouter();
  const workspace = useWorkspace();
  const run = workspace.getRun(runId);
  const watchRun = workspace.watchRun;
  const [actionsContainer, setActionsContainer] = useState<HTMLElement | null>(null);
  const decidedRef = useRef(false);
  const awaitingRef = useRef(false);

  useEffect(() => watchRun(runId), [runId, watchRun]);

  const awaiting = Boolean(run && isPendingApprovalRun(run));
  if (awaiting) awaitingRef.current = true;

  useEffect(() => {
    if (!run || !decidedRef.current) return;
    if (isPendingApprovalRun(run)) return;
    if (run.hasReport) {
      router.replace(`/runs/${run.id}/report`);
      return;
    }
    router.replace(`/runs/${run.id}`);
  }, [run, router]);

  if (!run) {
    if (!workspace.isMissing(runId)) {
      return (
        <div className="page">
          <LoadingSkeleton label="Loading review" />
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

  const gate = pendingReviewGateInfo(run);
  const isPlanApproval = gate.gate === "plan";
  const recorded = workspace.approvalFor(run.id);
  const approval = run.approval?.status === "pending" ? undefined : recorded;
  const collected = run.approval?.collected ?? run.collected;
  const critic = collected?.critic;
  const outline = run.approval?.outline ?? [];
  const unresolved = run.approval?.unresolved ?? [];
  const toolCalls = run.metrics?.toolCalls;
  const toolCallCap = run.metrics?.toolCallCap;
  const remainingBudget =
    toolCalls != null && toolCallCap != null ? Math.max(0, toolCallCap - toolCalls) : null;
  const budgetHigh =
    toolCalls != null && toolCallCap != null && toolCallCap > 0 && toolCalls / toolCallCap >= 0.8;
  const researchTasks = (run.approval?.tasks ?? []).filter((task) => task.taskType === "research");
  const downstreamTasks = (run.approval?.tasks ?? []).filter((task) => task.taskType !== "research");

  function markDecided() {
    decidedRef.current = true;
  }

  if (!awaiting) {
    return (
      <div className="page review-settled">
        <EmptyState
          title={awaitingRef.current ? "Review recorded" : "This run is not waiting for review"}
          body={
            run.hasReport
              ? "The approval gate is closed. Open the report or the execution graph."
              : "The approval gate is closed. Open the execution graph to follow the rest of the run."
          }
          action={
            <div className="run-actions">
              {run.hasReport ? (
                <Link className="btn btn-primary" href={`/runs/${run.id}/report`}>
                  Open report
                </Link>
              ) : null}
              <Link className="btn" href={`/runs/${run.id}`}>
                Open execution graph
              </Link>
            </div>
          }
        />
      </div>
    );
  }

  return (
    <div className="review-workspace">
      <header className="run-header review-header">
        <div className="run-header-main">
          <div className="run-header-copy">
            <p className="meta-label">{isPlanApproval ? "Plan review" : "Evidence review"}</p>
            <h1>{run.question}</h1>
            <div className="run-meta">
              <StatusBadge status={run.status} />
              <span className={`inbox-gate-pill inbox-gate-${gate.gate}`}>{gate.badgeLabel}</span>
              <span className="meta">{formatConfig(run.config)}</span>
              {toolCalls != null && toolCallCap != null ? (
                <span className={`meta run-budget-pill${budgetHigh ? " is-warning" : ""}`}>
                  Tools {toolCalls}/{toolCallCap}
                </span>
              ) : null}
            </div>
          </div>
          <div className="run-actions">
            <Link className="btn" href={`/runs/${run.id}`}>
              Open execution graph
              <ArrowRight aria-hidden="true" width={13} height={13} />
            </Link>
          </div>
        </div>
      </header>

      <p className="review-phone-hint">
        Review the details below, then use the actions at the bottom of the screen to approve or ask for changes.
      </p>

      <div className="review-workspace-body">
        <div className="review-main">
          {isPlanApproval ? (
            <PlanApprovalPanel
              key={run.approval?.planSnapshotHash ?? `${run.id}-plan`}
              approval={run.approval}
              layout="workspace"
              actionsContainer={actionsContainer}
              onApprove={async (input) => {
                const ok = await workspace.approvePlanRun(run.id, input);
                if (ok) markDecided();
                return ok;
              }}
              onReplan={(note) => workspace.replanRunRequest(run.id, note)}
            />
          ) : (
            <ApprovalPanel
              key={run.approval?.snapshotHash ?? run.id}
              approval={run.approval}
              decision={approval}
              layout="workspace"
              actionsContainer={actionsContainer}
              onDecide={(decision, note, options) => {
                markDecided();
                void workspace.recordApproval(run.id, decision, note, options);
              }}
            />
          )}
        </div>

        <aside className="review-rail" aria-label="Review context">
          {isPlanApproval ? (
            <PlanReviewRail
              run={run}
              researchCount={researchTasks.length}
              downstream={downstreamTasks.map((task) => task.title)}
              remainingBudget={remainingBudget}
              toolCalls={toolCalls}
              toolCallCap={toolCallCap}
            />
          ) : (
            <EvidenceReviewRail
              criticSummary={critic?.summary}
              issues={critic?.issues ?? []}
              gaps={critic?.gaps.length ?? 0}
              outline={outline}
              unresolved={unresolved}
              remainingBudget={remainingBudget}
              toolCalls={toolCalls}
              toolCallCap={toolCallCap}
              sourceCount={collected?.sources.length ?? run.sourceCount}
              passageCount={collected?.evidence.length ?? 0}
            />
          )}
        </aside>
      </div>

      <footer className="review-sticky-actions" ref={setActionsContainer} />
    </div>
  );
}

function PlanReviewRail({
  run,
  researchCount,
  downstream,
  remainingBudget,
  toolCalls,
  toolCallCap,
}: {
  run: Run;
  researchCount: number;
  downstream: string[];
  remainingBudget: number | null;
  toolCalls: number | undefined;
  toolCallCap: number | undefined;
}) {
  const allowed = run.approval?.allowedDomains ?? run.config.allowedDomains ?? [];
  const blocked = run.approval?.blockedDomains ?? run.config.blockedDomains ?? [];
  const seedUrls = run.approval?.seedUrls ?? run.config.seedUrls ?? [];
  const seedDocuments = run.approval?.seedDocuments ?? run.config.seedDocuments ?? [];
  const replanCount = run.approval?.replanCount ?? 0;
  const maxReplans = run.approval?.maxReplans ?? 2;

  return (
    <>
      <section className="review-rail-card">
        <p className="meta-label">Plan</p>
        <p className="review-rail-stat">
          {researchCount} research {researchCount === 1 ? "task" : "tasks"}
        </p>
        {downstream.length > 0 ? (
          <p className="meta">Then {downstream.join(" → ")}</p>
        ) : (
          <p className="meta">Researchers run after you approve this plan.</p>
        )}
        <p className="meta">
          Re-plans used: {replanCount}/{maxReplans}
        </p>
      </section>
      <BudgetCard
        remainingBudget={remainingBudget}
        toolCalls={toolCalls}
        toolCallCap={toolCallCap}
      />
      <section className="review-rail-card">
        <p className="meta-label">Guardrails and seeds</p>
        <p className="meta">
          {allowed.length > 0 ? `Allow ${allowed.join(", ")}` : "No allowed-domain list"}
        </p>
        <p className="meta">
          {blocked.length > 0 ? `Block ${blocked.join(", ")}` : "No blocked-domain list"}
        </p>
        <p className="meta">
          {seedUrls.length + seedDocuments.length > 0
            ? `${seedUrls.length} seed ${seedUrls.length === 1 ? "URL" : "URLs"} · ${
                seedDocuments.length
              } ${seedDocuments.length === 1 ? "document" : "documents"}`
            : "No seed sources attached"}
        </p>
      </section>
    </>
  );
}

function EvidenceReviewRail({
  criticSummary,
  issues,
  gaps,
  outline,
  unresolved,
  remainingBudget,
  toolCalls,
  toolCallCap,
  sourceCount,
  passageCount,
}: {
  criticSummary?: string;
  issues: string[];
  gaps: number;
  outline: { id: string; label: string }[];
  unresolved: string[];
  remainingBudget: number | null;
  toolCalls: number | undefined;
  toolCallCap: number | undefined;
  sourceCount: number;
  passageCount: number;
}) {
  return (
    <>
      <section className="review-rail-card">
        <p className="meta-label">Critic summary</p>
        <p className="body-copy review-rail-copy">
          {criticSummary?.trim() || "The critic has not stored a summary for this run."}
        </p>
        {issues.length > 0 ? (
          <ul className="dossier-list">
            {issues.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : (
          <p className="meta">No unresolved critic issues were stored.</p>
        )}
        {gaps > 0 ? (
          <p className="meta">
            {gaps} critic {gaps === 1 ? "gap" : "gaps"}
          </p>
        ) : null}
      </section>
      <section className="review-rail-card">
        <p className="meta-label">Proposed outline</p>
        {outline.length > 0 ? (
          <ol className="dossier-list">
            {outline.map((item) => (
              <li key={item.id}>{item.label}</li>
            ))}
          </ol>
        ) : (
          <p className="meta">No outline was stored for this gate.</p>
        )}
        <p className="meta">
          The review board marks outline coverage from remaining passages. An item stays unknown when no passage claim is linked tightly enough.
        </p>
        {unresolved.length > 0 ? (
          <ul className="dossier-list">
            {unresolved.map((item) => (
              <li key={item}>Unresolved: {item}</li>
            ))}
          </ul>
        ) : null}
      </section>
      <BudgetCard
        remainingBudget={remainingBudget}
        toolCalls={toolCalls}
        toolCallCap={toolCallCap}
      />
      <section className="review-rail-card">
        <p className="meta-label">Dossier</p>
        <p className="review-rail-stat">
          {sourceCount} {sourceCount === 1 ? "source" : "sources"} · {passageCount}{" "}
          {passageCount === 1 ? "passage" : "passages"}
        </p>
      </section>
    </>
  );
}

function BudgetCard({
  remainingBudget,
  toolCalls,
  toolCallCap,
}: {
  remainingBudget: number | null;
  toolCalls: number | undefined;
  toolCallCap: number | undefined;
}) {
  return (
    <section className="review-rail-card">
      <p className="meta-label">Remaining budget</p>
      {remainingBudget != null && toolCalls != null && toolCallCap != null ? (
        <>
          <p className="review-rail-stat">
            {remainingBudget} of {toolCallCap} tool {toolCallCap === 1 ? "call" : "calls"} left
          </p>
          <p className="meta">
            Used {toolCalls}/{toolCallCap}
          </p>
        </>
      ) : (
        <p className="meta">Search budget is not available for this run yet.</p>
      )}
    </section>
  );
}
