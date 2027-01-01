"use client";

import Link from "next/link";
import { deriveLiveInvestigation } from "@/lib/live-investigation";
import type { Graph, Run } from "@/lib/types";

export function LiveInvestigationView({
  run,
  graph,
  pinnedTaskId,
  onPinTask,
  onOpenConsole,
}: {
  run: Run;
  graph: Graph;
  pinnedTaskId: string | null;
  onPinTask: (taskId: string | null) => void;
  onOpenConsole: () => void;
}) {
  const live = deriveLiveInvestigation({ run, graph, pinnedTaskId });

  return (
    <section className="live-investigation" aria-label="Live investigation">
      <div className="live-investigation-head">
        <div>
          <p className="meta-label">{live.gateOpen ? "Review required" : "Live investigation"}</p>
          <h2 className="section-heading">{live.currentTaskTitle}</h2>
          <p className="meta">{live.note}</p>
        </div>
        <div className="run-actions">
          {live.nextActionHref ? (
            <Link className="btn btn-primary" href={live.nextActionHref}>
              {live.nextActionLabel}
            </Link>
          ) : null}
          <button type="button" className="btn" onClick={onOpenConsole}>
            Open operator console
          </button>
        </div>
      </div>

      <dl className="live-investigation-stats">
        <div>
          <dt>Current task</dt>
          <dd>{live.currentTaskTitle}</dd>
        </div>
        <div>
          <dt>Search budget</dt>
          <dd>{live.remainingBudgetLabel}</dd>
        </div>
        <div>
          <dt>Next action</dt>
          <dd>{live.nextActionLabel}</dd>
        </div>
      </dl>

      {live.currentFinding ? (
        <article className="live-finding-card">
          <p className="meta-label">Latest finished finding</p>
          <h3>{live.currentFinding.title}</h3>
          <p className="body-copy">{live.currentFinding.summary || "No summary was stored."}</p>
        </article>
      ) : (
        <p className="meta">
          {live.gateOpen
            ? "No live finding is shown while the gate is open."
            : "No finished finding is ready yet."}
        </p>
      )}

      <ol className="live-finding-list">
        {live.findings.map((finding) => (
          <li key={finding.taskId}>
            <button
              type="button"
              className={`live-finding-btn${pinnedTaskId === finding.taskId ? " is-selected" : ""}`}
              onClick={() => onPinTask(pinnedTaskId === finding.taskId ? null : finding.taskId)}
            >
              <strong>{finding.title}</strong>
              <span className="meta">
                {finding.stale ? "Updating" : finding.status}
                {pinnedTaskId === finding.taskId ? " · pinned" : ""}
              </span>
              <span>{finding.summary || "No summary was stored."}</span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}
