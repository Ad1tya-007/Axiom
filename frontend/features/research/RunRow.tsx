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
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@ui-sdk/react/hover-card";
import { AlertTriangle } from "lucide-react";
import { DropdownMenu } from "@/components/ui/DropdownMenu";
import { LiveDuration } from "@/components/ui/LiveDuration";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { formatCostEstimate, formatDuration, formatTimestamp } from "@/lib/formatters";
import { rerunHref } from "@/lib/run-actions";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";
import { isRunDeletable } from "@/lib/workspace-inbox";

export function RunRow({ run }: { run: Run }) {
  const router = useRouter();
  const { announce, deleteRunById } = useWorkspace();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const deletable = isRunDeletable(run);
  const model = run.config?.model || "—";
  const cost = formatCostEstimate(run.metrics?.costEstimate, {
    demoMode: run.demoMode,
    running: run.status === "running" || run.status === "queued",
  });

  async function handleDelete() {
    setDeleting(true);
    try {
      const ok = await deleteRunById(run.id);
      if (ok) setConfirmOpen(false);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <>
      <tr>
        <td style={{ maxWidth: 460 }}>
          <HoverCard>
            <HoverCardTrigger href={`/runs/${run.id}`} className="question-link">
              {run.question}
            </HoverCardTrigger>
            {run.parentRunId ? (
              <p className="meta run-row-lineage">Follow-up investigation</p>
            ) : run.followUpCount ? (
              <p className="meta run-row-lineage">
                {run.followUpCount} follow-up{run.followUpCount === 1 ? "" : "s"}
              </p>
            ) : null}
            <HoverCardContent>
              <p style={{ margin: 0, fontSize: 13, lineHeight: 1.45 }}>{run.question}</p>
              <p className="meta" style={{ marginTop: 8 }}>
                {run.id}
              </p>
            </HoverCardContent>
          </HoverCard>
        </td>
        <td>
          <StatusBadge status={run.status} />
        </td>
        <td className="meta run-model-cell">{model}</td>
        <td className="meta run-cost-cell">{cost}</td>
        <td className="meta">{run.sourceCount}</td>
        <td className="meta">
          {run.liveElapsedMs != null && run.status === "running" ? (
            <LiveDuration baseMs={run.liveElapsedMs} />
          ) : run.durationMs != null && run.status !== "queued" ? (
            formatDuration(run.durationMs)
          ) : (
            "—"
          )}
        </td>
        <td className="meta">{run.status === "running" ? "Live" : formatTimestamp(run.updatedAt)}</td>
        <td>
          <DropdownMenu
            label={`Actions for ${run.id}`}
            items={[
              { value: "open", label: "Open run" },
              { value: "report", label: run.hasReport ? "Open report" : "Report not ready", disabled: !run.hasReport },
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
              if (value === "rerun") router.push(rerunHref(run.id));
              if (value === "copy") {
                void navigator.clipboard.writeText(run.id);
                announce(`Copied ${run.id}`);
              }
              if (value === "delete" && deletable) setConfirmOpen(true);
            }}
          />
        </td>
      </tr>
      <Dialog open={confirmOpen} onOpenChange={(open) => !deleting && setConfirmOpen(open)}>
        <DialogBackdrop />
        <DialogContent>
          <div className="dialog-body">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle aria-hidden="true" style={{ width: 18, height: 18, color: "var(--status-warning)" }} />
              <DialogTitle className="section-heading">Delete this run?</DialogTitle>
            </div>
            <DialogDescription className="body-copy" style={{ marginTop: 10 }}>
              This permanently removes <strong>{run.question}</strong> and its collected evidence,
              graph, and report. Billing usage for the run is kept.
            </DialogDescription>
            <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "flex-end", gap: 8, marginTop: 18 }}>
              <button
                type="button"
                className="btn"
                disabled={deleting}
                onClick={() => setConfirmOpen(false)}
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
