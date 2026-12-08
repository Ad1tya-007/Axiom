"use client";

import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import type { ApprovalDecision, RunApproval } from "@/lib/types";

export function ApprovalPanel({
  approval,
  decision,
  onDecide,
}: {
  approval?: RunApproval;
  decision?: ApprovalDecision;
  onDecide: (decision: ApprovalDecision["decision"], note: string) => void;
}) {
  const [revising, setRevising] = useState(false);
  const [note, setNote] = useState("");
  const unresolved = approval?.unresolved ?? [];
  const outline = approval?.outline ?? [];

  return (
    <section className="banner" aria-label="Review required" style={{ marginTop: 12 }}>
      <p className="meta-label">Review required</p>
      <strong style={{ display: "block", marginTop: 4 }}>Evidence is ready for a decision</strong>
      {approval?.note ? <p style={{ margin: "6px 0 0" }}>{approval.note}</p> : null}
      {unresolved.length ? (
        <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
          {unresolved.map((item) => (
            <li key={item}>Unresolved: {item}</li>
          ))}
        </ul>
      ) : null}
      {outline.length ? (
        <ol style={{ margin: "8px 0 0", paddingLeft: 18 }}>
          {outline.map((item) => (
            <li key={item.id}>{item.label}</li>
          ))}
        </ol>
      ) : null}
      {decision ? (
        <p style={{ marginTop: 10 }}>
          Recorded as {decision.decision === "approved" ? "approved" : "a revision request"}
          {decision.note ? `: ${decision.note}` : ""}.
        </p>
      ) : (
        <div className="run-actions">
          <Button className="btn btn-primary" type="button" onClick={() => onDecide("approved", "")}>
            Approve synthesis
          </Button>
          <Button className="btn" type="button" onClick={() => setRevising((open) => !open)}>
            Request revision
          </Button>
        </div>
      )}
      {revising && !decision ? (
        <form
          style={{ marginTop: 10 }}
          onSubmit={(event) => {
            event.preventDefault();
            onDecide("revision", note.trim());
            setRevising(false);
          }}
        >
          <label className="meta-label" htmlFor="revision-note">
            What should be revised
          </label>
          <Textarea
            id="revision-note"
            value={note}
            onValueChange={setNote}
            rows={3}
            placeholder="Ask for the missing primary note, or name the claim to drop."
            style={{ marginTop: 6 }}
          />
          <div style={{ marginTop: 8 }}>
            <button className="btn" type="submit" disabled={note.trim().length === 0}>
              Send revision
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}
