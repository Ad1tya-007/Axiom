"use client";

import Link from "next/link";
import { Check, Circle, Pause, X } from "lucide-react";
import {
  deriveInvestigationProgress,
  formatRemainingBudget,
  type InvestigationProgress,
  type InvestigationStageState,
} from "@/lib/run-progress";
import type { Graph, Run } from "@/lib/types";

const STATE_LABEL: Record<InvestigationStageState, string> = {
  complete: "Complete",
  current: "Current",
  waiting: "Waiting",
  paused: "Paused",
  failed: "Failed",
  cancelled: "Cancelled",
};

function StageIcon({ state }: { state: InvestigationStageState }) {
  if (state === "complete") return <Check aria-hidden="true" />;
  if (state === "paused") return <Pause aria-hidden="true" />;
  if (state === "failed" || state === "cancelled") return <X aria-hidden="true" />;
  return <Circle aria-hidden="true" />;
}

export function RunProgressRail({
  run,
  graph,
  onResume,
}: {
  run: Run;
  graph: Graph;
  onResume?: () => void;
}) {
  const progress = deriveInvestigationProgress(run, graph);
  return (
    <section className="progress-rail" aria-label="Investigation progress">
      <ol className="progress-rail-steps">
        {progress.stages.map((stage, index) => (
          <li
            key={stage.id}
            className="progress-step"
            data-state={stage.state}
            aria-current={stage.state === "current" || stage.state === "paused" || stage.state === "failed" ? "step" : undefined}
          >
            {index > 0 ? <span className="progress-step-rule" aria-hidden="true" /> : null}
            <span className="progress-step-marker">
              <StageIcon state={stage.state} />
            </span>
            <span className="progress-step-copy">
              <span className="progress-step-label">{stage.label}</span>
              <span className="progress-step-state">{STATE_LABEL[stage.state]}</span>
            </span>
          </li>
        ))}
      </ol>
      <CurrentTaskCard progress={progress} onResume={onResume} />
    </section>
  );
}

function CurrentTaskCard({
  progress,
  onResume,
}: {
  progress: InvestigationProgress;
  onResume?: () => void;
}) {
  const action = progress.nextAction;
  return (
    <div className="progress-task-card">
      <div className="progress-task-copy">
        <p className="progress-task-kicker">{progress.waitingLabel}</p>
        <p className="progress-task-title">{progress.activeTaskTitle}</p>
      </div>
      <p className="progress-task-budget">{formatRemainingBudget(progress)}</p>
      <div className="progress-task-action">
        <span className="progress-task-action-label">Next</span>
        {action?.href ? (
          <Link className="btn btn-primary" href={action.href}>
            {action.label}
          </Link>
        ) : action?.kind === "resume" ? (
          <button type="button" className="btn btn-primary" onClick={onResume}>
            {action.label}
          </button>
        ) : (
          <span className="progress-task-wait">No action needed</span>
        )}
      </div>
    </div>
  );
}
