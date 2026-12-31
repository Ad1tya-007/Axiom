"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@ui-sdk/react/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@ui-sdk/react/select";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import { Textarea } from "@ui-sdk/react/textarea";
import { AlertCircle, ArrowRight, ChevronDown, Cpu, Gauge } from "lucide-react";
import Link from "next/link";
import { ComposerCostPreview } from "@/features/research/ComposerCostPreview";
import { getBillingSummary } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  buildComposerPreview,
  isBudgetLockedForBilling,
  isModelLockedForBilling,
} from "@/lib/billing";
import { modelOptions } from "@/lib/formatters";
import {
  formatRejectionFeedback,
  validateComposerPrompt,
  type PromptFeedback,
} from "@/lib/prompt-guard";
import { composerConfigFromRun, followUpAnchorId } from "@/lib/run-actions";
import { seedCount } from "@/lib/seed-sources";
import type { BillingSummary, ModelId, Report, Run, RunConfig } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const budgets = [
  { value: "tight", label: "Tight · 12 calls" },
  { value: "standard", label: "Standard · 30 calls" },
  { value: "extended", label: "Extended · 60 calls" },
] as const;

export function FollowUpComposer({
  run,
  report,
  seedQuestion,
}: {
  run: Run;
  report: Report;
  seedQuestion: string | null;
}) {
  const router = useRouter();
  const { status: authStatus } = useAuth();
  const { startFollowUp } = useWorkspace();
  const initial = composerConfigFromRun(run.config);
  const [question, setQuestion] = useState(seedQuestion ?? "");
  const [depth, setDepth] = useState<RunConfig["depth"]>(initial.depth);
  const [budget, setBudget] = useState<RunConfig["budget"]>(initial.budget);
  const [model, setModel] = useState<ModelId>(initial.model ?? "gpt-4o-mini");
  const [includeParentSources, setIncludeParentSources] = useState(true);
  const [feedback, setFeedback] = useState<PromptFeedback | null>(null);
  const [billingSummary, setBillingSummary] = useState<BillingSummary | null>(null);

  useEffect(() => {
    if (authStatus !== "authenticated") return;
    let active = true;
    getBillingSummary()
      .then((data) => {
        if (active) setBillingSummary(data);
      })
      .catch(() => {
        /* Follow-up composer still works if billing summary is unavailable. */
      });
    return () => {
      active = false;
    };
  }, [authStatus]);

  useEffect(() => {
    if (!seedQuestion) return;
    const input = document.getElementById("follow-up-question");
    if (input instanceof HTMLTextAreaElement) input.focus();
  }, [seedQuestion]);

  const unresolved = report.followUpContext?.unresolvedIssues ?? [];
  const limitations = report.limitations.filter((item) => item.trim());
  const inheritedSeedCount = seedCount(
    initial.seedUrls ?? [],
    initial.seedDocuments ?? [],
  );
  const preview = buildComposerPreview({
    depth,
    model,
    budget,
    seedCount: inheritedSeedCount,
    summary: billingSummary,
    startLabel: "Start follow-up",
  });

  async function submit() {
    if (preview.primaryAction.blocksSubmit) {
      if (preview.primaryAction.href) {
        router.push(preview.primaryAction.href);
      }
      return;
    }
    const clientIssue = validateComposerPrompt(question);
    if (clientIssue) {
      setFeedback(clientIssue);
      return;
    }
    const config: RunConfig = {
      ...composerConfigFromRun(run.config),
      depth,
      budget,
      model,
    };
    setFeedback(null);
    try {
      const child = await startFollowUp(run.id, {
        question: question.trim(),
        config,
        includeParentSources,
      });
      setQuestion("");
      router.push(`/runs/${child.id}`);
    } catch (caught) {
      setFeedback(formatRejectionFeedback(caught));
    }
  }

  return (
    <section
      id={followUpAnchorId()}
      className="follow-up-composer panel"
      aria-labelledby="follow-up-heading"
    >
      <div className="follow-up-composer-head">
        <h2 id="follow-up-heading">Continue / Follow up</h2>
        <p className="body-copy">
          Start a linked investigation that inherits this report’s summary, unresolved
          critic gaps, and limitations. You can upgrade depth, model, or budget before
          submitting.
        </p>
      </div>

      {unresolved.length > 0 || limitations.length > 0 ? (
        <ul className="follow-up-seed-list">
          {unresolved.slice(0, 3).map((item) => (
            <li key={`gap-${item}`}>
              <button
                type="button"
                className="follow-up-seed-btn"
                onClick={() =>
                  setQuestion(
                    `Follow up on this unresolved gap from “${run.question}”: ${item}`,
                  )
                }
              >
                Gap: {item}
              </button>
            </li>
          ))}
          {limitations.slice(0, 3).map((item) => (
            <li key={`limit-${item}`}>
              <button
                type="button"
                className="follow-up-seed-btn"
                onClick={() =>
                  setQuestion(
                    `Investigate this limitation from “${run.question}”: ${item}`,
                  )
                }
              >
                Limitation: {item}
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      <form
        className="composer follow-up-form"
        onSubmit={(event) => event.preventDefault()}
      >
        <label className="sr-only" htmlFor="follow-up-question">
          Follow-up question
        </label>
        <Textarea
          id="follow-up-question"
          value={question}
          onValueChange={(value) => {
            setQuestion(value);
            if (feedback) setFeedback(null);
          }}
          onKeyDown={(event) => {
            if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
              event.preventDefault();
              void submit();
            }
          }}
          placeholder="Ask a follow-up that builds on this report…"
          rows={3}
          aria-invalid={feedback ? true : undefined}
        />

        <div className="composer-row">
          <div className="composer-controls">
            <div className="composer-pill-group">
              <span className="composer-control-label" id="follow-up-depth-label">
                Depth
              </span>
              <SegmentedControl
                aria-labelledby="follow-up-depth-label"
                value={depth}
                onValueChange={(value) => value && setDepth(value as RunConfig["depth"])}
              >
                <SegmentedControlIndicator />
                <SegmentedControlItem value="survey">Survey</SegmentedControlItem>
                <SegmentedControlItem value="standard">Standard</SegmentedControlItem>
                <SegmentedControlItem value="deep">Deep</SegmentedControlItem>
              </SegmentedControl>
            </div>

            <div className="composer-select">
              <span className="composer-control-label" id="follow-up-budget-label">
                Budget
              </span>
              <Select
                value={budget}
                onValueChange={(value) => value && setBudget(value as RunConfig["budget"])}
              >
                <SelectTrigger className="composer-trigger" aria-labelledby="follow-up-budget-label">
                  <Gauge aria-hidden="true" className="trigger-icon" />
                  <SelectValue />
                  <ChevronDown aria-hidden="true" />
                </SelectTrigger>
                <SelectContent>
                  {budgets.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {isBudgetLockedForBilling(option.value, billingSummary)
                        ? `${option.label} · Pro`
                        : option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="composer-select">
              <span className="composer-control-label" id="follow-up-model-label">
                Model
              </span>
              <Select
                value={model}
                onValueChange={(value) => value && setModel(value as ModelId)}
              >
                <SelectTrigger className="composer-trigger" aria-labelledby="follow-up-model-label">
                  <Cpu aria-hidden="true" className="trigger-icon" />
                  <SelectValue />
                  <ChevronDown aria-hidden="true" />
                </SelectTrigger>
                <SelectContent>
                  {modelOptions.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {isModelLockedForBilling(option.value, billingSummary)
                        ? `${option.label} · Pro`
                        : option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <label className="follow-up-sources-toggle">
              <input
                type="checkbox"
                checked={includeParentSources}
                onChange={(event) => setIncludeParentSources(event.target.checked)}
              />
              <span>Include vetted parent sources</span>
            </label>
          </div>

          <div className="composer-submit-group">
            {preview.primaryAction.blocksSubmit && preview.primaryAction.href ? (
              <Link
                href={preview.primaryAction.href}
                className="btn btn-primary composer-submit"
              >
                {preview.primaryAction.label}
                <ArrowRight aria-hidden="true" />
              </Link>
            ) : (
              <Button
                className="btn btn-primary composer-submit"
                onClick={() => submit()}
                pendingAnnouncement="Starting follow-up"
                type="button"
              >
                <span data-show="idle">
                  {preview.primaryAction.label}
                  <ArrowRight aria-hidden="true" />
                </span>
                <span data-show="pending">Starting…</span>
              </Button>
            )}
          </div>
        </div>

        <ComposerCostPreview preview={preview} compact />
      </form>

      {feedback ? (
        <div role="alert" className={`composer-feedback composer-feedback--${feedback.tone}`}>
          <div className="composer-feedback-head">
            <AlertCircle aria-hidden="true" className="composer-feedback-icon" />
            <div className="composer-feedback-body">
              <strong className="composer-feedback-title">{feedback.title}</strong>
              <p className="composer-feedback-message">{feedback.message}</p>
            </div>
          </div>
        </div>
      ) : (
        <p className="composer-hint">
          The follow-up stays linked to this report. Parent source IDs are not reused as
          citations; the new run gathers its own evidence.
        </p>
      )}
    </section>
  );
}
