"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  Dialog,
  DialogBackdrop,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@ui-sdk/react/dialog";
import { AlertTriangle } from "lucide-react";
import { DropdownMenu } from "@/components/ui/DropdownMenu";
import { LiveDuration } from "@/components/ui/LiveDuration";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { RunRow } from "@/features/research/RunRow";
import { formatCostEstimate, formatDuration, formatTimestamp } from "@/lib/formatters";
import { compareHref, rerunHref } from "@/lib/run-actions";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";
import { isRunDeletable } from "@/lib/workspace-inbox";

export function RunTable({ runs }: { runs: Run[] }) {
  const { deleteRunById } = useWorkspace();
  const [pendingDelete, setPendingDelete] = useState<Run | null>(null);
  const [deleting, setDeleting] = useState(false);

  async function handleDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      const ok = await deleteRunById(pendingDelete.id);
      if (ok) setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <>
      <div className="panel table-scroll run-table-desktop">
        <table className="data">
          <caption className="sr-only">Research runs</caption>
          <thead>
            <tr>
              <th scope="col">Research question</th>
              <th scope="col">Status</th>
              <th scope="col">Model</th>
              <th scope="col">Cost</th>
              <th scope="col">Sources</th>
              <th scope="col">Duration</th>
              <th scope="col">Updated</th>
              <th scope="col">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <RunRow key={run.id} run={run} onRequestDelete={setPendingDelete} />
            ))}
          </tbody>
        </table>
      </div>
      <ul className="run-card-list" aria-label="Research runs">
        {runs.map((run) => (
          <li key={run.id}>
            <RunCard run={run} onRequestDelete={setPendingDelete} />
          </li>
        ))}
      </ul>
      <Dialog
        open={pendingDelete != null}
        onOpenChange={(open) => !deleting && !open && setPendingDelete(null)}
      >
        <DialogBackdrop />
        <DialogContent>
          <div className="dialog-body">
            <div className="dialog-title-row">
              <AlertTriangle aria-hidden="true" className="dialog-warning-icon" />
              <DialogTitle className="section-heading">Delete this run?</DialogTitle>
            </div>
            <DialogDescription className="body-copy dialog-copy">
              This permanently removes <strong>{pendingDelete?.question}</strong> and its collected
              evidence, graph, and report. Billing usage for the run is kept.
            </DialogDescription>
            <div className="dialog-actions">
              <button
                type="button"
                className="btn"
                disabled={deleting}
                onClick={() => setPendingDelete(null)}
              >
                Keep run
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={deleting}
                onClick={() => void handleDelete()}
              >
                {deleting ? "Deleting…" : "Delete run"}
              </button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

function RunCard({
  run,
  onRequestDelete,
}: {
  run: Run;
  onRequestDelete?: (run: Run) => void;
}) {
  const router = useRouter();
  const { announce } = useWorkspace();
  const deletable = isRunDeletable(run);
  const model = run.config?.model || "Default model";
  const cost = formatCostEstimate(run.metrics?.costEstimate, {
    demoMode: run.demoMode,
    running: run.status === "running" || run.status === "queued",
  });
  const duration =
    run.liveElapsedMs != null && run.status === "running" ? (
      <LiveDuration baseMs={run.liveElapsedMs} />
    ) : run.durationMs != null && run.status !== "queued" ? (
      formatDuration(run.durationMs)
    ) : (
      "—"
    );

  return (
    <article className="run-card">
      <div className="run-card-top">
        <a href={`/runs/${run.id}`} className="question-link">
          {run.question}
        </a>
        {run.parentRunId ? (
          <p className="meta run-row-lineage">
            Follow-up of {run.parentRun?.question || "a parent investigation"}
          </p>
        ) : run.followUpCount ? (
          <p className="meta run-row-lineage">
            {run.followUpCount} follow-up{run.followUpCount === 1 ? "" : "s"} in this family
          </p>
        ) : null}
        <DropdownMenu
          label={`Actions for ${run.question}`}
          items={[
            { value: "open", label: "Open run" },
            { value: "report", label: run.hasReport ? "Open report" : "Report not ready", disabled: !run.hasReport },
            ...(run.hasReport && run.parentRunId
              ? [{ value: "compare-parent", label: "Compare with parent" }]
              : []),
            ...(run.hasReport && (run.followUpCount ?? 0) > 0
              ? [{ value: "compare-follow-up", label: "Compare with follow-up" }]
              : []),
            { value: "rerun", label: "Re-run with changes" },
            { value: "copy", label: "Copy run id" },
            {
              value: "delete",
              label: deletable ? "Delete run" : "Cancel before deleting",
              disabled: !deletable,
            },
          ]}
          onAction={(value) => {
            if (value === "open") router.push(`/runs/${run.id}`);
            if (value === "report" && run.hasReport) router.push(`/runs/${run.id}/report`);
            if (value === "compare-parent" && run.hasReport && run.parentRunId) {
              router.push(compareHref(run.id, run.parentRunId));
            }
            if (value === "compare-follow-up" && run.hasReport) {
              router.push(`/runs/${run.id}/compare`);
            }
            if (value === "rerun") router.push(rerunHref(run.id));
            if (value === "copy") {
              void navigator.clipboard.writeText(run.id);
              announce(`Copied ${run.id}`);
            }
            if (value === "delete" && deletable) onRequestDelete?.(run);
          }}
        />
      </div>
      <div className="run-card-meta">
        <StatusBadge status={run.status} />
        <span className="meta">{model}</span>
        <span className="meta">{cost}</span>
        <span className="meta">
          {run.sourceCount} {run.sourceCount === 1 ? "source" : "sources"}
        </span>
        <span className="meta">{duration}</span>
        <span className="meta">{run.status === "running" ? "Live" : formatTimestamp(run.updatedAt)}</span>
      </div>
      <div className="run-card-actions">
        <a className="btn" href={`/runs/${run.id}`}>
          Open run
        </a>
        {run.hasReport ? (
          <a className="btn btn-primary" href={`/runs/${run.id}/report`}>
            Open report
          </a>
        ) : null}
      </div>
    </article>
  );
}
