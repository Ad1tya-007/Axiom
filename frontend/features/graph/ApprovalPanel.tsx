"use client";

import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import type { ApprovalDecision } from "@/lib/types";

export function ApprovalPanel({
  decision,
  onDecide,
}: {
  decision?: ApprovalDecision;
  onDecide: (decision: ApprovalDecision["decision"], note: string) => void;
}) {
  const [revising, setRevising] = useState(false);
  const [note, setNote] = useState("");

  return (
    <section className="banner" aria-label="Review required" style={{ marginTop: 12 }}>
      <p className="meta-label">Review required</p>
      <strong style={{ display: "block", marginTop: 4 }}>Evidence is ready for a decision</strong>
      <p style={{ margin: "6px 0 0" }}>
        Nine passages match the PostgreSQL 16 and 18 notes. Two vendor sentences claim a recovery bound the notes do not state. Synthesis stays queued until this preview records a choice. The choice is not sent to a worker.
      </p>
      <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
        <li>Unresolved: the “WAL volume” bound is not in the release notes.</li>
        <li>Unresolved: “effectively instant” is a blog phrase, not a measured result.</li>
      </ul>
      {decision ? (
        <p style={{ marginTop: 10 }}>
          Recorded locally as {decision.decision === "approved" ? "approved" : "a revision request"}
          {decision.note ? `: ${decision.note}` : ""}. Synthesis did not start.
        </p>
      ) : (
        <div className="run-actions">
          <Tooltip>
            <TooltipTrigger className="btn btn-primary" onClick={() => onDecide("approved", "")}>
              Approve synthesis
            </TooltipTrigger>
            <TooltipContent>Stores the approval in this browser only.</TooltipContent>
          </Tooltip>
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
              Save revision note
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}
