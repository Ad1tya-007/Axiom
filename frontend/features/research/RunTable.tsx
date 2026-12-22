"use client";

import { useState } from "react";
import {
  Dialog,
  DialogBackdrop,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@ui-sdk/react/dialog";
import { AlertTriangle } from "lucide-react";
import { RunRow } from "@/features/research/RunRow";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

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
      <div className="panel table-scroll">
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
      <Dialog
        open={pendingDelete != null}
        onOpenChange={(open) => !deleting && !open && setPendingDelete(null)}
      >
        <DialogBackdrop />
        <DialogContent>
          <div className="dialog-body">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle aria-hidden="true" style={{ width: 18, height: 18, color: "var(--status-warning)" }} />
              <DialogTitle className="section-heading">Delete this run?</DialogTitle>
            </div>
            <DialogDescription className="body-copy" style={{ marginTop: 10 }}>
              This permanently removes <strong>{pendingDelete?.question}</strong> and its collected
              evidence, graph, and report. Billing usage for the run is kept.
            </DialogDescription>
            <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "flex-end", gap: 8, marginTop: 18 }}>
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
