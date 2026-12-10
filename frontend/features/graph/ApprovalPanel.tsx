"use client";

import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { CollectedEvidence } from "@/features/graph/CollectedEvidence";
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

  const collected = approval?.collected;
  const criticSummary = collected?.critic?.summary;

  return (
    <section className="banner approval-banner" aria-label="Review required">
      <div className="approval-head">
        <div className="approval-copy">
          <p className="meta-label">Review required</p>
          <strong>Evidence is ready for a decision</strong>
          {criticSummary ? <p className="dossier-clamp">{criticSummary}</p> : null}
          {approval?.note ? <p className="dossier-clamp">{approval.note}</p> : null}
        </div>
        {decision ? (
          <p className="approval-recorded">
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
      </div>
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
      {collected ? (
        <CollectedEvidence collected={collected} outline={outline} />
      ) : (
        <>
          {unresolved.length ? (
            <ul className="dossier-list">
              {unresolved.map((item) => (
                <li key={item}>Unresolved: {item}</li>
              ))}
            </ul>
          ) : null}
          {outline.length ? (
            <ol className="dossier-list">
              {outline.map((item) => (
                <li key={item.id}>{item.label}</li>
              ))}
            </ol>
          ) : null}
        </>
      )}
    </section>
  );
}
