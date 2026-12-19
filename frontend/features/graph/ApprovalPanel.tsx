"use client";

import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { CollectedEvidence } from "@/features/graph/CollectedEvidence";
import {
  MAX_REVISION_TARGETS,
  computeEvidenceSelection,
  toggleIdInSet,
  toggleTargetTaskId,
} from "@/lib/approval-selection";
import type { ApprovalDecision, ApprovalDecisionOptions, RunApproval } from "@/lib/types";

export function ApprovalPanel({
  approval,
  decision,
  onDecide,
}: {
  approval?: RunApproval;
  decision?: ApprovalDecision;
  onDecide: (
    decision: ApprovalDecision["decision"],
    note: string,
    options?: ApprovalDecisionOptions,
  ) => void;
}) {
  const [revising, setRevising] = useState(false);
  const [guidance, setGuidance] = useState("");
  const [revisionNote, setRevisionNote] = useState("");
  const [targetTaskIds, setTargetTaskIds] = useState<string[]>([]);
  const [excludedSourceIds, setExcludedSourceIds] = useState<Set<string>>(() => new Set());
  const [excludedEvidenceIds, setExcludedEvidenceIds] = useState<Set<string>>(() => new Set());

  const unresolved = approval?.unresolved ?? [];
  const outline = approval?.outline ?? [];
  const collected = approval?.collected;
  const criticSummary = collected?.critic?.summary;
  const isEditable = !decision && approval?.status === "pending";

  const selection = computeEvidenceSelection(
    collected,
    excludedSourceIds,
    excludedEvidenceIds,
  );
  const findings = collected?.findings ?? [];

  function handleApprove() {
    if (!selection.canApprove) return;
    onDecide("approved", guidance.trim(), {
      excludedSourceIds: selection.excludedSourceIds,
      excludedEvidenceIds: Array.from(selection.effectiveExcludedEvidenceIds).sort(),
    });
  }

  function handleReviseSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = revisionNote.trim();
    if (!trimmed) return;
    onDecide("revision", trimmed, {
      targetTaskIds: targetTaskIds.length > 0 ? targetTaskIds : undefined,
    });
    setRevising(false);
  }

  return (
    <section className="banner approval-banner" aria-label="Review required">
      <div className="approval-head">
        <div className="approval-copy">
          <p className="meta-label">Review required</p>
          <strong>Evidence is ready for a decision</strong>
          {criticSummary ? <p className="dossier-clamp">{criticSummary}</p> : null}
          {approval?.note ? <p className="dossier-clamp">{approval.note}</p> : null}
          {isEditable && collected ? (
            <div className="approval-selection-row">
              <span
                className={`approval-selection-pill${selection.canApprove ? "" : " is-invalid"}`}
              >
                {selection.summaryLabel}
              </span>
              {!selection.canApprove ? (
                <span className="plan-validation-error" role="alert">
                  Keep at least one source and evidence passage to approve synthesis.
                </span>
              ) : null}
            </div>
          ) : null}
        </div>
        {decision ? (
          <p className="approval-recorded">
            Recorded as {decision.decision === "approved" ? "approved" : "a revision request"}
            {decision.note ? `: ${decision.note}` : ""}.
          </p>
        ) : (
          <div className="run-actions">
            <Button
              className="btn btn-primary"
              type="button"
              disabled={!selection.canApprove}
              onClick={handleApprove}
            >
              Approve synthesis
            </Button>
            <Button className="btn" type="button" onClick={() => setRevising((open) => !open)}>
              Request revision
            </Button>
          </div>
        )}
      </div>

      {!decision && !revising ? (
        <div className="approval-guidance">
          <label className="meta-label" htmlFor="synthesis-guidance">
            Synthesis guidance (optional)
          </label>
          <input
            id="synthesis-guidance"
            type="text"
            className="plan-input"
            value={guidance}
            maxLength={2000}
            onChange={(event) => setGuidance(event.target.value)}
            placeholder="Optional steering note for the synthesizer (e.g., focus on trade-offs, keep summary concise)."
          />
        </div>
      ) : null}

      {revising && !decision ? (
        <form className="approval-revision-form" onSubmit={handleReviseSubmit}>
          {findings.length > 0 ? (
            <fieldset className="approval-revision-targets">
              <legend className="meta-label">
                Target specific research tasks (optional, up to {MAX_REVISION_TARGETS})
              </legend>
              <div className="approval-target-list">
                {findings.map((finding) => {
                  const checked = targetTaskIds.includes(finding.taskId);
                  const disabled = !checked && targetTaskIds.length >= MAX_REVISION_TARGETS;
                  return (
                    <label
                      key={finding.taskId}
                      className={`approval-target-chip${checked ? " is-selected" : ""}${
                        disabled ? " is-disabled" : ""
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={disabled}
                        onChange={() =>
                          setTargetTaskIds((current) =>
                            toggleTargetTaskId(current, finding.taskId, MAX_REVISION_TARGETS),
                          )
                        }
                      />
                      <span className="approval-target-id">{finding.taskId}</span>
                      <span className="approval-target-title">{finding.title}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          ) : null}
          <label className="meta-label" htmlFor="revision-note">
            What should be revised
          </label>
          <Textarea
            id="revision-note"
            value={revisionNote}
            onValueChange={setRevisionNote}
            rows={3}
            placeholder="Ask for the missing primary note, or name the claim to drop."
            style={{ marginTop: 6 }}
          />
          <div style={{ marginTop: 8 }}>
            <button className="btn" type="submit" disabled={revisionNote.trim().length === 0}>
              Send revision
            </button>
          </div>
        </form>
      ) : null}

      {collected ? (
        <CollectedEvidence
          collected={collected}
          outline={outline}
          editable={isEditable}
          excludedSourceIds={excludedSourceIds}
          excludedEvidenceIds={selection.effectiveExcludedEvidenceIds}
          cascadedEvidenceIds={selection.cascadedEvidenceIds}
          onToggleSource={(sourceId) =>
            setExcludedSourceIds((current) => toggleIdInSet(current, sourceId))
          }
          onToggleEvidence={(evidenceId) =>
            setExcludedEvidenceIds((current) => toggleIdInSet(current, evidenceId))
          }
        />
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
