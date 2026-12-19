"use client";

import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { Plus, RotateCcw, Shield, Trash2 } from "lucide-react";
import { parseDomainInput } from "@/lib/formatters";
import type { ApprovePlanInput, RunApproval } from "@/lib/types";

type DraftTask = {
  key: string;
  id?: string;
  title: string;
  question: string;
  included: boolean;
};

const MAX_RESEARCH_TASKS = 8;

function initialDrafts(approval?: RunApproval): DraftTask[] {
  const tasks = (approval?.tasks ?? []).filter((task) => task.taskType === "research");
  return tasks.map((task) => ({
    key: task.id,
    id: task.id,
    title: task.title,
    question: task.question,
    included: true,
  }));
}

export function PlanApprovalPanel({
  approval,
  onApprove,
  onReplan,
}: {
  approval?: RunApproval;
  onApprove: (input: Omit<ApprovePlanInput, "planSnapshotHash">) => Promise<boolean>;
  onReplan: (note: string) => Promise<boolean>;
}) {
  const [drafts, setDrafts] = useState<DraftTask[]>(() => initialDrafts(approval));
  const [addedCount, setAddedCount] = useState(0);
  const [allowedText, setAllowedText] = useState(() =>
    (approval?.allowedDomains ?? []).join(", "),
  );
  const [blockedText, setBlockedText] = useState(() =>
    (approval?.blockedDomains ?? []).join(", "),
  );
  const [guardrailsOpen, setGuardrailsOpen] = useState(
    () =>
      Boolean(approval?.allowedDomains?.length) ||
      Boolean(approval?.blockedDomains?.length),
  );
  const [replanning, setReplanning] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [validationError, setValidationError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const replanCount = approval?.replanCount ?? 0;
  const maxReplans = approval?.maxReplans ?? 2;
  const canReplan = replanCount < maxReplans;
  const activeDrafts = drafts.filter((task) => task.included);
  const downstreamTasks = (approval?.tasks ?? []).filter(
    (task) => task.taskType !== "research",
  );

  function updateTask(key: string, patch: Partial<DraftTask>) {
    setDrafts((current) =>
      current.map((item) => (item.key === key ? { ...item, ...patch } : item)),
    );
    if (validationError) setValidationError("");
  }

  function addTask() {
    if (activeDrafts.length >= MAX_RESEARCH_TASKS) {
      setValidationError(`Plans can include at most ${MAX_RESEARCH_TASKS} research tasks.`);
      return;
    }
    const nextIndex = addedCount + 1;
    setAddedCount(nextIndex);
    setDrafts((current) => [
      ...current,
      {
        key: `added-${nextIndex}`,
        title: "",
        question: "",
        included: true,
      },
    ]);
    if (validationError) setValidationError("");
  }

  function removeAddedTask(key: string) {
    setDrafts((current) => current.filter((item) => item.key !== key));
    if (validationError) setValidationError("");
  }

  async function handleApprove() {
    const included = drafts.filter((task) => task.included);
    if (included.length === 0) {
      setValidationError("Keep at least one research task before approving the plan.");
      return;
    }
    if (included.length > MAX_RESEARCH_TASKS) {
      setValidationError(`Plans can include at most ${MAX_RESEARCH_TASKS} research tasks.`);
      return;
    }
    for (const task of included) {
      if (!task.title.trim() || !task.question.trim()) {
        setValidationError("Every included research task needs both a title and a question.");
        return;
      }
    }
    setValidationError("");
    setSubmitting(true);
    try {
      await onApprove({
        note: "",
        tasks: included.map((task) => ({
          ...(task.id ? { id: task.id } : {}),
          title: task.title.trim(),
          question: task.question.trim(),
        })),
        allowedDomains: parseDomainInput(allowedText),
        blockedDomains: parseDomainInput(blockedText),
      });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleReplanSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = feedback.trim();
    if (!trimmed || !canReplan) return;
    setSubmitting(true);
    try {
      const ok = await onReplan(trimmed);
      if (ok) {
        setFeedback("");
        setReplanning(false);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="banner approval-banner plan-approval-banner" aria-label="Plan review required">
      <div className="approval-head">
        <div className="approval-copy">
          <p className="meta-label">Plan review required</p>
          <strong>Review and edit the research plan before any tools run</strong>
          <p className="plan-approval-sub">
            {activeDrafts.length} active research {activeDrafts.length === 1 ? "task" : "tasks"}
            {downstreamTasks.length > 0
              ? ` · followed by ${downstreamTasks.map((t) => t.title).join(" → ")}`
              : ""}
            {replanCount > 0 ? ` · Re-plans used: ${replanCount}/${maxReplans}` : ""}
          </p>
        </div>
        <div className="run-actions">
          <Button
            className="btn btn-primary"
            type="button"
            disabled={submitting}
            onClick={() => void handleApprove()}
          >
            Approve &amp; run plan
          </Button>
          <Button
            className="btn"
            type="button"
            disabled={!canReplan || submitting}
            onClick={() => setReplanning((open) => !open)}
          >
            <RotateCcw aria-hidden="true" className="btn-inline-icon" />
            {canReplan ? "Re-plan" : `Re-plan limit (${maxReplans}/${maxReplans})`}
          </Button>
        </div>
      </div>

      {replanning && canReplan ? (
        <form className="plan-replan-form" onSubmit={(event) => void handleReplanSubmit(event)}>
          <label className="meta-label" htmlFor="plan-feedback-note">
            Feedback for the supervisor
          </label>
          <Textarea
            id="plan-feedback-note"
            value={feedback}
            onValueChange={setFeedback}
            rows={2}
            placeholder="Ask to narrow the scope, add a comparison axis, or focus on primary documentation."
            style={{ marginTop: 6 }}
          />
          <div className="plan-replan-actions">
            <button
              className="btn"
              type="submit"
              disabled={submitting || feedback.trim().length === 0}
            >
              Request re-plan
            </button>
          </div>
        </form>
      ) : null}

      <div className="plan-task-list" role="list" aria-label="Proposed research tasks">
        {drafts.map((task, index) => {
          const isOnlyActive = task.included && activeDrafts.length <= 1;
          return (
            <div
              key={task.key}
              role="listitem"
              className={`plan-task-row${task.included ? "" : " plan-task-dropped"}`}
            >
              <div className="plan-task-toggle">
                <input
                  type="checkbox"
                  aria-label={`Include task ${task.title || index + 1}`}
                  checked={task.included}
                  disabled={isOnlyActive}
                  onChange={(event) => updateTask(task.key, { included: event.target.checked })}
                />
              </div>
              <div className="plan-task-fields">
                <input
                  type="text"
                  className="plan-input plan-title-input"
                  aria-label={`Task ${index + 1} title`}
                  placeholder="Task title"
                  value={task.title}
                  disabled={!task.included}
                  onChange={(event) => updateTask(task.key, { title: event.target.value })}
                />
                <input
                  type="text"
                  className="plan-input plan-question-input"
                  aria-label={`Task ${index + 1} question`}
                  placeholder="Sub-question for the researcher"
                  value={task.question}
                  disabled={!task.included}
                  onChange={(event) => updateTask(task.key, { question: event.target.value })}
                />
              </div>
              {!task.id ? (
                <button
                  type="button"
                  className="btn plan-remove-btn"
                  aria-label="Remove added task"
                  onClick={() => removeAddedTask(task.key)}
                >
                  <Trash2 aria-hidden="true" className="btn-inline-icon" />
                </button>
              ) : (
                <span className="meta plan-task-id">{task.id}</span>
              )}
            </div>
          );
        })}
      </div>

      <div className="plan-footer-controls">
        <button
          type="button"
          className="btn plan-add-btn"
          disabled={activeDrafts.length >= MAX_RESEARCH_TASKS || submitting}
          onClick={addTask}
        >
          <Plus aria-hidden="true" className="btn-inline-icon" />
          Add task
        </button>
        <button
          type="button"
          className="btn plan-guardrails-btn"
          aria-expanded={guardrailsOpen}
          onClick={() => setGuardrailsOpen((open) => !open)}
        >
          <Shield aria-hidden="true" className="btn-inline-icon" />
          Domain guardrails
        </button>
      </div>

      {guardrailsOpen ? (
        <div className="plan-guardrails-grid">
          <label className="guardrail-field">
            <span className="meta-label">Allowed domains (optional)</span>
            <input
              type="text"
              className="plan-input"
              value={allowedText}
              onChange={(event) => setAllowedText(event.target.value)}
              placeholder="e.g. postgresql.org, arxiv.org"
            />
          </label>
          <label className="guardrail-field">
            <span className="meta-label">Blocked domains (optional)</span>
            <input
              type="text"
              className="plan-input"
              value={blockedText}
              onChange={(event) => setBlockedText(event.target.value)}
              placeholder="e.g. reddit.com, medium.com"
            />
          </label>
        </div>
      ) : null}

      {validationError ? (
        <p role="alert" className="plan-validation-error">
          {validationError}
        </p>
      ) : null}
    </section>
  );
}
