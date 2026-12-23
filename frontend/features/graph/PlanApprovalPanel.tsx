"use client";

import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { Paperclip, Plus, RotateCcw, Shield, Trash2, X } from "lucide-react";
import { extractSeedDocument } from "@/lib/api";
import { parseDomainInput } from "@/lib/formatters";
import {
  MAX_SEED_DOCUMENTS,
  SEED_FILE_ACCEPT,
  formatSeedCharCount,
  parseSeedUrlInput,
  validateSeedFile,
} from "@/lib/seed-sources";
import type { ApprovePlanInput, RunApproval, SeedDocument } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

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
  layout = "banner",
  actionsContainer = null,
}: {
  approval?: RunApproval;
  onApprove: (input: Omit<ApprovePlanInput, "planSnapshotHash">) => Promise<boolean>;
  onReplan: (note: string) => Promise<boolean>;
  layout?: "banner" | "workspace";
  actionsContainer?: HTMLElement | null;
}) {
  const { profiles } = useWorkspace();
  const [drafts, setDrafts] = useState<DraftTask[]>(() => initialDrafts(approval));
  const [addedCount, setAddedCount] = useState(0);
  const [allowedText, setAllowedText] = useState(() =>
    (approval?.allowedDomains ?? []).join(", "),
  );
  const [blockedText, setBlockedText] = useState(() =>
    (approval?.blockedDomains ?? []).join(", "),
  );
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [guardrailsOpen, setGuardrailsOpen] = useState(
    () =>
      Boolean(approval?.allowedDomains?.length) ||
      Boolean(approval?.blockedDomains?.length),
  );
  const [seedsOpen, setSeedsOpen] = useState(
    () => Boolean(approval?.seedUrls?.length) || Boolean(approval?.seedDocuments?.length),
  );
  const [seedUrls, setSeedUrls] = useState<string[]>(() => approval?.seedUrls ?? []);
  const [seedDocuments, setSeedDocuments] = useState<SeedDocument[]>(
    () => approval?.seedDocuments ?? [],
  );
  const [seedUrlText, setSeedUrlText] = useState("");
  const [seedError, setSeedError] = useState("");
  const [uploadingSeed, setUploadingSeed] = useState(false);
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
      const pendingUrls = parseSeedUrlInput(seedUrlText);
      if (pendingUrls.error) {
        setSeedsOpen(true);
        setSeedError(pendingUrls.error);
        setSubmitting(false);
        return;
      }
      const nextSeedUrls = [...seedUrls];
      for (const url of pendingUrls.urls) {
        if (!nextSeedUrls.includes(url)) nextSeedUrls.push(url);
      }
      await onApprove({
        note: "",
        tasks: included.map((task) => ({
          ...(task.id ? { id: task.id } : {}),
          title: task.title.trim(),
          question: task.question.trim(),
        })),
        allowedDomains: parseDomainInput(allowedText),
        blockedDomains: parseDomainInput(blockedText),
        seedUrls: nextSeedUrls,
        seedDocuments,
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

  const decisionActions: ReactNode = (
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
  );

  return (
    <section
      className={`banner approval-banner plan-approval-banner${
        layout === "workspace" ? " approval-workspace" : ""
      }`}
      aria-label="Plan review required"
    >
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
        {actionsContainer ? null : decisionActions}
      </div>
      {actionsContainer ? createPortal(decisionActions, actionsContainer) : null}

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
            className="review-note-input"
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
        <button
          type="button"
          className="btn plan-guardrails-btn"
          aria-expanded={seedsOpen}
          onClick={() => setSeedsOpen((open) => !open)}
        >
          <Paperclip aria-hidden="true" className="btn-inline-icon" />
          Seed sources
        </button>
      </div>

      {guardrailsOpen ? (
        <div className="plan-guardrails-grid">
          <label className="guardrail-field guardrail-field--wide">
            <span className="meta-label">Apply saved guardrail profile</span>
            <select
              className="plan-input"
              value={selectedProfileId}
              onChange={(event) => {
                const id = event.target.value;
                setSelectedProfileId(id);
                const profile = profiles.find((item) => item.id === id);
                if (!profile) return;
                setAllowedText(profile.allowedDomains.join(", "));
                setBlockedText(profile.blockedDomains.join(", "));
              }}
            >
              <option value="">Choose a saved profile…</option>
              {profiles.map((profile) => (
                <option key={profile.id} value={profile.id}>
                  {profile.name}
                </option>
              ))}
            </select>
          </label>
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

      {seedsOpen ? (
        <div className="composer-seeds">
          <label className="guardrail-field">
            <span className="meta-label">Seed URLs</span>
            <div className="seed-url-row">
              <input
                type="text"
                className="plan-input"
                value={seedUrlText}
                onChange={(event) => setSeedUrlText(event.target.value)}
                placeholder="https://www.postgresql.org/docs/current/wal.html"
              />
              <button
                type="button"
                className="btn"
                onClick={() => {
                  const parsed = parseSeedUrlInput(seedUrlText);
                  if (parsed.error) {
                    setSeedError(parsed.error);
                    return;
                  }
                  setSeedUrls((current) => {
                    const next = [...current];
                    for (const url of parsed.urls) {
                      if (!next.includes(url)) next.push(url);
                    }
                    return next;
                  });
                  setSeedUrlText("");
                  setSeedError("");
                }}
              >
                Add URL
              </button>
            </div>
          </label>
          <label className="guardrail-field">
            <span className="meta-label">Upload PDF or Markdown</span>
            <input
              type="file"
              accept={SEED_FILE_ACCEPT}
              multiple
              disabled={uploadingSeed}
              onChange={(event) => {
                const files = event.target.files;
                event.target.value = "";
                if (!files?.length) return;
                void (async () => {
                  if (seedDocuments.length + files.length > MAX_SEED_DOCUMENTS) {
                    setSeedError(`Attach at most ${MAX_SEED_DOCUMENTS} documents.`);
                    return;
                  }
                  setUploadingSeed(true);
                  setSeedError("");
                  try {
                    const uploaded: SeedDocument[] = [];
                    for (const file of Array.from(files)) {
                      const issue = validateSeedFile(file);
                      if (issue) {
                        setSeedError(issue);
                        return;
                      }
                      uploaded.push(await extractSeedDocument(file));
                    }
                    setSeedDocuments((current) => [...current, ...uploaded]);
                  } catch (caught) {
                    setSeedError(
                      caught instanceof Error ? caught.message : "Could not extract that document.",
                    );
                  } finally {
                    setUploadingSeed(false);
                  }
                })();
              }}
            />
          </label>
          {seedUrls.length || seedDocuments.length ? (
            <ul className="seed-chip-list">
              {seedUrls.map((url) => (
                <li key={url} className="seed-chip">
                  <span>{url}</span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Remove seed URL ${url}`}
                    onClick={() => setSeedUrls((current) => current.filter((item) => item !== url))}
                  >
                    <X aria-hidden="true" width={12} height={12} />
                  </button>
                </li>
              ))}
              {seedDocuments.map((document) => (
                <li key={document.id} className="seed-chip">
                  <span>
                    {document.filename} · {formatSeedCharCount(document.charCount)}
                  </span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Remove seed document ${document.filename}`}
                    onClick={() =>
                      setSeedDocuments((current) => current.filter((item) => item.id !== document.id))
                    }
                  >
                    <X aria-hidden="true" width={12} height={12} />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="composer-hint" style={{ margin: 0 }}>
              Review or attach seed URLs and documents before researchers start fetching.
            </p>
          )}
          {seedError ? (
            <p role="alert" className="plan-validation-error">
              {seedError}
            </p>
          ) : null}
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
