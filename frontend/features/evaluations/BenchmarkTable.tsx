"use client";

import Link from "next/link";
import { useState } from "react";
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerTitle,
} from "@ui-sdk/react/drawer";
import { ExternalLink, LoaderCircle, Play, Square } from "lucide-react";
import type { BenchmarkRow, EvalStatus } from "@/lib/types";

const statusMap: Record<EvalStatus, "completed" | "failed" | "awaiting_review" | "queued"> = {
  passed: "completed",
  failed: "failed",
  partial: "awaiting_review",
  not_run: "queued",
};

const statusLabel: Record<EvalStatus, string> = {
  passed: "Passed",
  failed: "Failed",
  partial: "Partial",
  not_run: "Not run",
};

function formatCost(cost: string | null | undefined, simulated: boolean | null | undefined) {
  if (simulated) return "$0.00 (simulated)";
  if (!cost) return "—";
  const value = Number(cost);
  if (!Number.isFinite(value)) return "—";
  if (value <= 0) return "$0.00";
  if (value < 0.0001) return "<$0.0001";
  if (value < 0.1) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(2)}`;
}

export function BenchmarkTable({
  rows,
  selectedIds,
  onToggleSelect,
  onToggleSelectAll,
  onRunOne,
  onCancelRun,
  startingIds,
}: {
  rows: BenchmarkRow[];
  selectedIds: Set<string>;
  onToggleSelect: (id: string) => void;
  onToggleSelectAll: (ids: string[], checked: boolean) => void;
  onRunOne: (id: string) => void;
  onCancelRun: (runId: string) => void;
  startingIds: Set<string>;
}) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selected = selectedId ? (rows.find((row) => row.id === selectedId) ?? null) : null;
  const visibleIds = rows.map((row) => row.id);
  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id));

  return (
    <>
      <div className="panel table-scroll">
        <table className="data">
          <caption className="sr-only">Benchmark questions</caption>
          <thead>
            <tr>
              <th scope="col" style={{ width: 36 }}>
                <input
                  type="checkbox"
                  className="eval-checkbox"
                  aria-label="Select all visible benchmark questions"
                  checked={allVisibleSelected}
                  onChange={(event) => onToggleSelectAll(visibleIds, event.target.checked)}
                />
              </th>
              <th scope="col">Question</th>
              <th scope="col">Category</th>
              <th scope="col">Completion</th>
              <th scope="col">Citation score</th>
              <th scope="col">Recovery</th>
              <th scope="col">Status</th>
              <th scope="col">Action</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const isActive = Boolean(row.activeRunId);
              const isStarting = startingIds.has(row.id);
              const runLinkId = row.activeRunId ?? row.latestRunId ?? null;
              return (
                <tr key={row.id}>
                  <td>
                    <input
                      type="checkbox"
                      className="eval-checkbox"
                      aria-label={`Select benchmark ${row.id}`}
                      checked={selectedIds.has(row.id)}
                      onChange={() => onToggleSelect(row.id)}
                    />
                  </td>
                  <td style={{ maxWidth: 400 }}>
                    <button
                      type="button"
                      onClick={() => setSelectedId(row.id)}
                      className="question-link"
                      style={{
                        background: "none",
                        border: 0,
                        padding: 0,
                        textAlign: "left",
                        color: "inherit",
                      }}
                    >
                      <span className="meta">{row.id}</span>
                      <span style={{ display: "block" }}>{row.question}</span>
                    </button>
                  </td>
                  <td>{row.category}</td>
                  <td>
                    {row.completion == null ? "—" : row.completion === "yes" ? "Yes" : "No"}
                  </td>
                  <td className="meta">
                    {row.citation ? `${row.citation.supported}/${row.citation.sampled}` : "—"}
                  </td>
                  <td>{row.recovery}</td>
                  <td>
                    {isActive || isStarting ? (
                      <span className="badge" data-status="running">
                        <LoaderCircle aria-hidden="true" />
                        {isStarting ? "Starting" : row.activePhase || "Running"}
                      </span>
                    ) : (
                      <span className="badge" data-status={statusMap[row.status]}>
                        {statusLabel[row.status]}
                      </span>
                    )}
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      {isActive && row.activeRunId ? (
                        <>
                          <Link href={`/runs/${row.activeRunId}`} className="btn btn-sm">
                            Inspect
                          </Link>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => onCancelRun(row.activeRunId!)}
                            aria-label={`Cancel benchmark ${row.id}`}
                          >
                            <Square aria-hidden="true" />
                            Cancel
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={isStarting}
                            onClick={() => onRunOne(row.id)}
                            aria-label={`Run benchmark ${row.id}`}
                          >
                            <Play aria-hidden="true" />
                            {row.status === "not_run" ? "Run" : "Re-run"}
                          </button>
                          {runLinkId ? (
                            <Link
                              href={`/runs/${runLinkId}`}
                              className="icon-button"
                              style={{ minHeight: 28, width: 28, padding: 0 }}
                              aria-label={`Inspect latest run for ${row.id}`}
                              title="Inspect latest run"
                            >
                              <ExternalLink aria-hidden="true" />
                            </Link>
                          ) : null}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Drawer open={selected != null} onOpenChange={(open) => !open && setSelectedId(null)} side="right">
        <DrawerBackdrop />
        <DrawerContent>
          <p className="meta-label">{selected?.id}</p>
          <DrawerTitle className="section-heading" style={{ marginTop: 8, fontSize: 18, lineHeight: 1.35 }}>
            {selected?.question}
          </DrawerTitle>
          <DrawerDescription className="body-copy" style={{ marginTop: 8 }}>
            {selected?.category} ·{" "}
            {selected
              ? selected.activeRunId
                ? selected.activePhase || "Running"
                : statusLabel[selected.status]
              : ""}
          </DrawerDescription>
          {selected ? (
            <div style={{ marginTop: 14 }}>
              <p className="meta-label">Rubric</p>
              <p className="body-copy">{selected.rubric}</p>
              <p className="meta-label" style={{ marginTop: 14 }}>Notes</p>
              <p className="body-copy">{selected.notes}</p>
              <dl className="kv" style={{ marginTop: 14 }}>
                <dt>Completion</dt>
                <dd>
                  {selected.completion == null ? "Not run" : selected.completion === "yes" ? "Yes" : "No"}
                </dd>
                <dt>Citation</dt>
                <dd>
                  {selected.citation
                    ? `${selected.citation.supported} / ${selected.citation.sampled}`
                    : "Not scored"}
                </dd>
                <dt>Coverage</dt>
                <dd>
                  {selected.coverage
                    ? `${selected.coverage.supported} / ${selected.coverage.required} required facts`
                    : "Not scored"}
                </dd>
                <dt>Tool calls</dt>
                <dd>{selected.toolCalls != null ? selected.toolCalls : "—"}</dd>
                <dt>Recovery</dt>
                <dd>{selected.recovery}</dd>
                <dt>Mode / Model</dt>
                <dd>
                  {selected.simulated == null
                    ? "—"
                    : selected.simulated
                      ? "Simulated"
                      : selected.model || "Live"}
                </dd>
                <dt>Cost</dt>
                <dd>{formatCost(selected.costEstimate, selected.simulated)}</dd>
              </dl>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 16 }}>
                {selected.activeRunId ? (
                  <>
                    <Link href={`/runs/${selected.activeRunId}`} className="btn btn-primary">
                      Inspect active run
                    </Link>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => onCancelRun(selected.activeRunId!)}
                    >
                      Cancel run
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={startingIds.has(selected.id)}
                      onClick={() => onRunOne(selected.id)}
                    >
                      <Play aria-hidden="true" />
                      {selected.status === "not_run" ? "Run benchmark" : "Re-run benchmark"}
                    </button>
                    {selected.latestRunId ? (
                      <Link href={`/runs/${selected.latestRunId}`} className="btn">
                        View run
                      </Link>
                    ) : null}
                    {selected.latestRunId && selected.latestRunStatus === "COMPLETED" ? (
                      <Link href={`/runs/${selected.latestRunId}/report`} className="btn">
                        Report
                      </Link>
                    ) : null}
                  </>
                )}
              </div>
              <p className="meta" style={{ marginTop: 14 }}>
                A dash means the question was not scored, not that the score is zero.
              </p>
            </div>
          ) : null}
          <DrawerClose className="btn" style={{ marginTop: 16 }}>Close</DrawerClose>
        </DrawerContent>
      </Drawer>
    </>
  );
}
