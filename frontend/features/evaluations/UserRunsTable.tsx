"use client";

import Link from "next/link";
import { LoaderCircle, Square } from "lucide-react";
import { formatTimestamp } from "@/lib/formatters";
import type { EvaluatedUserRun } from "@/lib/types";

const statusMap: Record<
  EvaluatedUserRun["status"],
  "completed" | "failed" | "awaiting_review" | "running"
> = {
  passed: "completed",
  partial: "awaiting_review",
  failed: "failed",
  running: "running",
};

const statusLabel: Record<EvaluatedUserRun["status"], string> = {
  passed: "Passed",
  partial: "Partial",
  failed: "Failed",
  running: "Running",
};

function formatRunCost(row: EvaluatedUserRun) {
  if (row.status === "running") return "—";
  if (row.simulated) return "$0.00";
  if (!row.costEstimate) return "—";
  const value = Number(row.costEstimate);
  if (!Number.isFinite(value)) return "—";
  if (value <= 0) return "$0.00";
  if (value < 0.0001) return "<$0.0001";
  if (value < 0.1) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(2)}`;
}

export function UserRunsTable({
  rows,
  onCancel,
}: {
  rows: EvaluatedUserRun[];
  onCancel: (runId: string) => void;
}) {
  if (rows.length === 0) {
    return (
      <div className="panel panel-pad">
        <p className="body-copy" style={{ margin: 0 }}>
          No user research runs have been recorded yet.{" "}
          <Link href="/research" style={{ color: "var(--signal)", textDecoration: "underline" }}>
            Start a research run
          </Link>{" "}
          to score real questions automatically.
        </p>
      </div>
    );
  }

  return (
    <div className="panel table-scroll">
      <table className="data">
        <caption className="sr-only">Evaluated user research runs</caption>
        <thead>
          <tr>
            <th scope="col">Question</th>
            <th scope="col">Mode / Model</th>
            <th scope="col">Completion</th>
            <th scope="col">Citation</th>
            <th scope="col">Coverage</th>
            <th scope="col">Tools</th>
            <th scope="col">Cost</th>
            <th scope="col">Status</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.runId}>
              <td style={{ maxWidth: 360 }}>
                <Link href={`/runs/${row.runId}`} className="question-link">
                  <span>{row.question}</span>
                </Link>
                <span className="meta" style={{ display: "block", marginTop: 2 }}>
                  {formatTimestamp(row.createdAt)}
                </span>
              </td>
              <td className="meta">
                {row.simulated ? "Simulated" : row.model || "Live"}
              </td>
              <td>
                {row.completion == null ? "—" : row.completion === "yes" ? "Yes" : "No"}
              </td>
              <td className="meta">
                {row.citation ? `${row.citation.supported}/${row.citation.sampled}` : "—"}
              </td>
              <td className="meta">
                {row.coverage ? `${row.coverage.supported}/${row.coverage.required}` : "—"}
              </td>
              <td className="meta">{row.toolCalls}</td>
              <td className="meta">{formatRunCost(row)}</td>
              <td>
                <span className="badge" data-status={statusMap[row.status]}>
                  {row.status === "running" ? <LoaderCircle aria-hidden="true" /> : null}
                  {row.status === "running" ? row.phase : statusLabel[row.status]}
                </span>
              </td>
              <td>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  {row.status === "running" ? (
                    <>
                      <Link href={`/runs/${row.runId}`} className="btn btn-sm">
                        Inspect
                      </Link>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => onCancel(row.runId)}
                        aria-label={`Cancel run ${row.question}`}
                      >
                        <Square aria-hidden="true" />
                        Cancel
                      </button>
                    </>
                  ) : (
                    <>
                      <Link href={`/runs/${row.runId}`} className="btn btn-sm">
                        Graph
                      </Link>
                      {row.hasReport ? (
                        <Link href={`/runs/${row.runId}/report`} className="btn btn-sm">
                          Report
                        </Link>
                      ) : null}
                    </>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
