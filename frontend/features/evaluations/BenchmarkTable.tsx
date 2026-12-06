"use client";

import { useState } from "react";
import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerDescription, DrawerTitle } from "@ui-sdk/react/drawer";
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

export function BenchmarkTable({ rows }: { rows: BenchmarkRow[] }) {
  const [selected, setSelected] = useState<BenchmarkRow | null>(null);

  return (
    <>
      <div className="panel table-scroll">
        <table className="data">
          <caption className="sr-only">Sample benchmark questions</caption>
          <thead>
            <tr>
              <th scope="col">Question</th>
              <th scope="col">Category</th>
              <th scope="col">Completion</th>
              <th scope="col">Citation score</th>
              <th scope="col">Recovery</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td style={{ maxWidth: 420 }}>
                  <button
                    type="button"
                    onClick={() => setSelected(row)}
                    className="question-link"
                    style={{ background: "none", border: 0, padding: 0, textAlign: "left", color: "inherit" }}
                  >
                    <span className="meta">{row.id}</span>
                    <span style={{ display: "block" }}>{row.question}</span>
                  </button>
                </td>
                <td>{row.category}</td>
                <td>{row.completion == null ? "—" : row.completion === "yes" ? "Yes" : "No"}</td>
                <td className="meta">
                  {row.citation ? `${row.citation.supported}/${row.citation.sampled}` : "—"}
                </td>
                <td>{row.recovery}</td>
                <td>
                  <span className="badge" data-status={statusMap[row.status]}>
                    {statusLabel[row.status]}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Drawer open={selected != null} onOpenChange={(open) => !open && setSelected(null)} side="right">
        <DrawerBackdrop />
        <DrawerContent>
          <p className="meta-label">{selected?.id}</p>
          <DrawerTitle className="section-heading" style={{ marginTop: 8, fontSize: 18, lineHeight: 1.35 }}>
            {selected?.question}
          </DrawerTitle>
          <DrawerDescription className="body-copy" style={{ marginTop: 8 }}>
            {selected?.category} · {selected ? statusLabel[selected.status] : ""}
          </DrawerDescription>
          {selected ? (
            <div style={{ marginTop: 14 }}>
              <p className="meta-label">Rubric · sample-rubric-0.3</p>
              <p className="body-copy">{selected.rubric}</p>
              <p className="meta-label" style={{ marginTop: 14 }}>Notes</p>
              <p className="body-copy">{selected.notes}</p>
              <dl className="kv" style={{ marginTop: 14 }}>
                <dt>Completion</dt>
                <dd>{selected.completion == null ? "Not run" : selected.completion === "yes" ? "Yes" : "No"}</dd>
                <dt>Citation</dt>
                <dd>{selected.citation ? `${selected.citation.supported} / ${selected.citation.sampled}` : "Not scored"}</dd>
                <dt>Recovery</dt>
                <dd>{selected.recovery}</dd>
              </dl>
              <p className="meta" style={{ marginTop: 14 }}>
                Sample evaluation. A dash means the question was not scored, not that the score is zero.
              </p>
            </div>
          ) : null}
          <DrawerClose className="btn" style={{ marginTop: 16 }}>Close</DrawerClose>
        </DrawerContent>
      </Drawer>
    </>
  );
}
