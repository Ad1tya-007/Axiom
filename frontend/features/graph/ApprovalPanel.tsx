"use client";

import { useMemo, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { CollectedEvidence } from "@/features/graph/CollectedEvidence";
import { EvidenceReviewBoard } from "@/features/graph/EvidenceReviewBoard";
import {
  MAX_REVISION_TARGETS,
  collectTriageCounts,
  computeEvidenceSelection,
  excludeEvidenceIds,
  formatTriageCountLabel,
  includeAllEvidence,
  isInjectionOrUnclearPassage,
  isSnippetOnlyPassage,
  matchingEvidenceIds,
  toggleIdInSet,
  toggleTargetTaskId,
  type EvidenceTriageFilter,
} from "@/lib/approval-selection";
import type { ApprovalDecision, ApprovalDecisionOptions, RunApproval } from "@/lib/types";

export function ApprovalPanel({
  approval,
  decision,
  onDecide,
  layout = "banner",
  actionsContainer = null,
}: {
  approval?: RunApproval;
  decision?: ApprovalDecision;
  onDecide: (
    decision: ApprovalDecision["decision"],
    note: string,
    options?: ApprovalDecisionOptions,
  ) => void;
  layout?: "banner" | "workspace";
  actionsContainer?: HTMLElement | null;
}) {
  const [revising, setRevising] = useState(false);
  const [guidance, setGuidance] = useState("");
  const [revisionNote, setRevisionNote] = useState("");
  const [targetTaskIds, setTargetTaskIds] = useState<string[]>([]);
  const [excludedSourceIds, setExcludedSourceIds] = useState<Set<string>>(() => new Set());
  const [excludedEvidenceIds, setExcludedEvidenceIds] = useState<Set<string>>(() => new Set());
  const [triageFilter, setTriageFilter] = useState<EvidenceTriageFilter>({});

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
  const triageCounts = useMemo(() => collectTriageCounts(collected), [collected]);
  const snippetIds = useMemo(
    () => matchingEvidenceIds(collected, isSnippetOnlyPassage),
    [collected],
  );
  const flaggedIds = useMemo(
    () => matchingEvidenceIds(collected, isInjectionOrUnclearPassage),
    [collected],
  );
  const allSnippetExcluded =
    snippetIds.length > 0 && snippetIds.every((id) => selection.effectiveExcludedEvidenceIds.has(id));
  const allFlaggedExcluded =
    flaggedIds.length > 0 && flaggedIds.every((id) => selection.effectiveExcludedEvidenceIds.has(id));
  const hasExclusions =
    selection.includedSources < selection.totalSources ||
    selection.includedEvidence < selection.totalEvidence;
  const filterActive = Boolean(triageFilter.taskId || triageFilter.domain);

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

  function handleIncludeAll() {
    const next = includeAllEvidence();
    setExcludedSourceIds(next.excludedSourceIds);
    setExcludedEvidenceIds(next.excludedEvidenceIds);
  }

  const decisionActions: ReactNode = decision ? (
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
  );

  return (
    <section
      className={`banner approval-banner${layout === "workspace" ? " approval-workspace" : ""}`}
      aria-label="Review required"
    >
      <div className="approval-head">
        <div className="approval-copy">
          <p className="meta-label">Review required</p>
          <strong>Evidence is ready for a decision</strong>
          {criticSummary && layout !== "workspace" ? (
            <p className="dossier-clamp">{criticSummary}</p>
          ) : null}
          {approval?.note ? <p className="dossier-clamp">{approval.note}</p> : null}
          {isEditable && collected ? (
            <div className="approval-selection-row">
              <span
                className={`approval-selection-pill${selection.canApprove ? "" : " is-invalid"}`}
              >
                {selection.summaryLabel}
              </span>
              <span className="approval-selection-pill">
                {formatTriageCountLabel(
                  selection.includedSources,
                  selection.totalSources,
                  "source",
                )}
              </span>
              <span className="approval-selection-pill">
                {formatTriageCountLabel(
                  selection.includedEvidence,
                  selection.totalEvidence,
                  "passage",
                )}
              </span>
              {!selection.canApprove ? (
                <span className="plan-validation-error" role="alert">
                  Keep at least one source and evidence passage to approve synthesis.
                </span>
              ) : null}
            </div>
          ) : null}
        </div>
        {actionsContainer ? null : decisionActions}
      </div>
      {actionsContainer ? createPortal(decisionActions, actionsContainer) : null}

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
            className="review-note-input"
          />
          <div style={{ marginTop: 8 }}>
            <button className="btn" type="submit" disabled={revisionNote.trim().length === 0}>
              Send revision
            </button>
          </div>
        </form>
      ) : null}

      {isEditable && collected ? (
        <div className="evidence-triage" aria-label="Bulk evidence triage">
          <div className="evidence-triage-row">
            <span className="meta-label">Bulk triage</span>
            <button
              type="button"
              className={`triage-chip${allSnippetExcluded ? " is-active" : ""}`}
              disabled={snippetIds.length === 0}
              onClick={() =>
                setExcludedEvidenceIds((current) => excludeEvidenceIds(current, snippetIds))
              }
            >
              Exclude all snippet_only
              {triageCounts.snippetOnly ? ` (${triageCounts.snippetOnly})` : ""}
            </button>
            <button
              type="button"
              className={`triage-chip${allFlaggedExcluded ? " is-active" : ""}`}
              disabled={flaggedIds.length === 0}
              onClick={() =>
                setExcludedEvidenceIds((current) => excludeEvidenceIds(current, flaggedIds))
              }
            >
              Exclude injection_flagged / unclear
              {triageCounts.injectionOrUnclear ? ` (${triageCounts.injectionOrUnclear})` : ""}
            </button>
            <button
              type="button"
              className="triage-chip"
              disabled={!hasExclusions}
              onClick={handleIncludeAll}
            >
              Include all
            </button>
          </div>
          <div className="evidence-triage-row">
            <span className="meta-label">Filter</span>
            <button
              type="button"
              className={`triage-chip${!filterActive ? " is-active" : ""}`}
              onClick={() => setTriageFilter({})}
            >
              All items
            </button>
            {triageCounts.tasks.map((task) => (
              <button
                key={task.id}
                type="button"
                className={`triage-chip${triageFilter.taskId === task.id ? " is-active" : ""}`}
                onClick={() =>
                  setTriageFilter((current) => ({
                    ...current,
                    taskId: current.taskId === task.id ? null : task.id,
                  }))
                }
              >
                {task.id}
                <span className="meta"> · {task.count}</span>
              </button>
            ))}
            {triageCounts.domains.map((item) => (
              <button
                key={item.domain}
                type="button"
                className={`triage-chip${triageFilter.domain === item.domain ? " is-active" : ""}`}
                onClick={() =>
                  setTriageFilter((current) => ({
                    ...current,
                    domain: current.domain === item.domain ? null : item.domain,
                  }))
                }
              >
                {item.domain}
                <span className="meta"> · {item.count}</span>
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {collected && layout === "workspace" ? (
        <EvidenceReviewBoard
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
      ) : collected ? (
        <CollectedEvidence
          collected={collected}
          outline={outline}
          editable={isEditable}
          excludedSourceIds={excludedSourceIds}
          excludedEvidenceIds={selection.effectiveExcludedEvidenceIds}
          cascadedEvidenceIds={selection.cascadedEvidenceIds}
          triageFilter={triageFilter}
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
