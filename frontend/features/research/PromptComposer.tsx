"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useRouter, useSearchParams } from "next/navigation";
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
import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  CheckSquare,
  ChevronDown,
  Cpu,
  Gauge,
  Globe,
  Paperclip,
  Shield,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { extractSeedDocument, getBillingSummary } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  isBudgetLockedForBilling,
  isModelLockedForBilling,
  remainingRunsCopy,
} from "@/lib/billing";
import { modelOptions, parseDomainInput } from "@/lib/formatters";
import {
  readPlanApprovalPreference,
  subscribePlanApprovalPreference,
  writePlanApprovalPreference,
} from "@/lib/preferences";
import {
  formatRejectionFeedback,
  validateComposerPrompt,
  type PromptFeedback,
} from "@/lib/prompt-guard";
import {
  MAX_SEED_DOCUMENTS,
  SEED_FILE_ACCEPT,
  formatSeedCharCount,
  parseSeedUrlInput,
  seedCount,
  validateSeedFile,
} from "@/lib/seed-sources";
import {
  composerConfigFromRun,
  domainListToInput,
} from "@/lib/run-actions";
import type { BillingSummary, ModelId, Run, RunConfig, SeedDocument } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const budgets = [
  { value: "tight", label: "Tight · 12 calls" },
  { value: "standard", label: "Standard · 30 calls" },
  { value: "extended", label: "Extended · 60 calls" },
] as const;

const sourceOptions = [
  { value: "open-web", label: "Open web" },
  { value: "primary", label: "Primary literature" },
  { value: "mixed", label: "Mixed sources" },
] as const;

const starterPrompts = [
  "How does Postgres replay a WAL record after a crash?",
  "How have evaluation suites measured citation faithfulness since 2023?",
  "Can single-node SQLite replace PostgreSQL for checkpointed agent runs?",
] as const;

export function PromptComposer() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rerunId = searchParams.get("rerun");
  const { status: authStatus } = useAuth();
  const { startRun, loadRun } = useWorkspace();
  const [question, setQuestion] = useState("");
  const [depth, setDepth] = useState<RunConfig["depth"]>("standard");
  const [sources, setSources] = useState<RunConfig["sources"]>("mixed");
  const [budget, setBudget] = useState<RunConfig["budget"]>("standard");
  const [model, setModel] = useState<ModelId>("gpt-4o-mini");
  const requirePlanApproval = useSyncExternalStore(
    subscribePlanApprovalPreference,
    readPlanApprovalPreference,
    () => true,
  );
  const [guardrailsOpen, setGuardrailsOpen] = useState(false);
  const [allowedDomainsText, setAllowedDomainsText] = useState("");
  const [blockedDomainsText, setBlockedDomainsText] = useState("");
  const [seedsOpen, setSeedsOpen] = useState(false);
  const [seedUrlText, setSeedUrlText] = useState("");
  const [seedUrls, setSeedUrls] = useState<string[]>([]);
  const [seedDocuments, setSeedDocuments] = useState<SeedDocument[]>([]);
  const [seedError, setSeedError] = useState("");
  const [uploadingSeed, setUploadingSeed] = useState(false);
  const [feedback, setFeedback] = useState<PromptFeedback | null>(null);
  const [billingSummary, setBillingSummary] = useState<BillingSummary | null>(null);
  const [rerunSource, setRerunSource] = useState<Run | null>(null);
  const [rerunError, setRerunError] = useState("");

  useEffect(() => {
    if (authStatus !== "authenticated") return;
    let active = true;
    getBillingSummary()
      .then((data) => {
        if (active) setBillingSummary(data);
      })
      .catch(() => {
        /* Non-blocking: composer works normally if billing summary is unavailable. */
      });
    return () => {
      active = false;
    };
  }, [authStatus]);

  useEffect(() => {
    if (!rerunId) return;
    let active = true;
    loadRun(rerunId)
      .then((loaded) => {
        if (!active) return;
        if (!loaded) {
          setRerunSource(null);
          setRerunError("That run could not be loaded for re-run.");
          return;
        }
        const config = composerConfigFromRun(loaded.config);
        setQuestion(loaded.question);
        setDepth(config.depth);
        setSources(config.sources);
        setBudget(config.budget);
        setModel(config.model ?? "gpt-4o-mini");
        setAllowedDomainsText(domainListToInput(config.allowedDomains));
        setBlockedDomainsText(domainListToInput(config.blockedDomains));
        if ((config.allowedDomains?.length ?? 0) + (config.blockedDomains?.length ?? 0) > 0) {
          setGuardrailsOpen(true);
        }
        if (typeof config.requirePlanApproval === "boolean") {
          writePlanApprovalPreference(config.requirePlanApproval);
        }
        setRerunSource(loaded);
        setRerunError("");
        setFeedback(null);
      })
      .catch(() => {
        if (!active) return;
        setRerunSource(null);
        setRerunError("That run could not be loaded for re-run.");
      });
    return () => {
      active = false;
    };
  }, [loadRun, rerunId]);

  const usagePill = remainingRunsCopy(billingSummary);

  const allowedCount = parseDomainInput(allowedDomainsText).length;
  const blockedCount = parseDomainInput(blockedDomainsText).length;
  const guardrailCount = allowedCount + blockedCount;
  const attachedSeedCount = seedCount(seedUrls, seedDocuments);

  function togglePlanApproval() {
    writePlanApprovalPreference(!requirePlanApproval);
  }

  async function submit() {
    const clientIssue = validateComposerPrompt(question);
    if (clientIssue) {
      setFeedback(clientIssue);
      return Promise.resolve();
    }
    const trimmed = question.trim();
    const allowedDomains = parseDomainInput(allowedDomainsText);
    const blockedDomains = parseDomainInput(blockedDomainsText);
    const pendingUrls = parseSeedUrlInput(seedUrlText);
    if (pendingUrls.error) {
      setSeedsOpen(true);
      setSeedError(pendingUrls.error);
      return Promise.resolve();
    }
    const nextSeedUrls = [...seedUrls];
    for (const url of pendingUrls.urls) {
      if (!nextSeedUrls.includes(url)) nextSeedUrls.push(url);
    }
    const config: RunConfig = {
      depth,
      sources,
      budget,
      model,
      requirePlanApproval,
      ...(allowedDomains.length ? { allowedDomains } : {}),
      ...(blockedDomains.length ? { blockedDomains } : {}),
      ...(nextSeedUrls.length ? { seedUrls: nextSeedUrls } : {}),
      ...(seedDocuments.length ? { seedDocuments } : {}),
    };
    setFeedback(null);
    try {
      const run = await startRun({ question: trimmed, config });
      setQuestion("");
      setSeedUrlText("");
      setSeedUrls([]);
      setSeedDocuments([]);
      setSeedError("");
      router.push(`/runs/${run.id}`);
    } catch (caught) {
      setFeedback(formatRejectionFeedback(caught));
    }
  }

  function addSeedUrls() {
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
  }

  async function uploadSeedFiles(files: FileList | null) {
    if (!files?.length) return;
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
      setSeedError(caught instanceof Error ? caught.message : "Could not extract that document.");
    } finally {
      setUploadingSeed(false);
    }
  }

  function applyStarter(prompt: string) {
    setQuestion(prompt);
    setFeedback(null);
    const input = document.getElementById("research-question");
    if (input instanceof HTMLTextAreaElement) {
      input.focus();
    }
  }

  return (
    <div className="composer-wrap">
      {rerunId && rerunSource ? (
        <p className="banner composer-rerun-banner" role="status">
          Re-running with changes from “{rerunSource.question}”. Question, domain
          guardrails, and config are pre-filled so you can upgrade depth, model, or
          budget before starting a new run.
        </p>
      ) : null}
      {rerunId && rerunError ? (
        <p className="banner banner-error" role="alert">
          {rerunError}
        </p>
      ) : null}
      <form
        className="composer"
        onSubmit={(event) => event.preventDefault()}
      >
        <label className="sr-only" htmlFor="research-question">
          Research question
        </label>
        <Textarea
          id="research-question"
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
          placeholder="Ask anything to research deeply…"
          rows={3}
          aria-invalid={feedback ? true : undefined}
          aria-describedby={feedback ? "composer-error" : "composer-hint"}
        />

        <div className="composer-row">
          <div className="composer-controls">
            <div className="composer-pill-group">
              <span className="sr-only" id="depth-label">Depth</span>
              <SegmentedControl
                aria-labelledby="depth-label"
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
              <span className="sr-only" id="source-label">Sources</span>
              <Select value={sources} onValueChange={(value) => value && setSources(value as RunConfig["sources"])}>
                <SelectTrigger className="composer-trigger" aria-labelledby="source-label">
                  <Globe aria-hidden="true" className="trigger-icon" />
                  <SelectValue />
                  <ChevronDown aria-hidden="true" />
                </SelectTrigger>
                <SelectContent>
                  {sourceOptions.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="composer-select">
              <span className="sr-only" id="budget-label">Budget</span>
              <Select value={budget} onValueChange={(value) => value && setBudget(value as RunConfig["budget"])}>
                <SelectTrigger className="composer-trigger" aria-labelledby="budget-label">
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
              <span className="sr-only" id="model-label">Model</span>
              <Select value={model} onValueChange={(value) => value && setModel(value as ModelId)}>
                <SelectTrigger className="composer-trigger" aria-labelledby="model-label">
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

            <button
              type="button"
              className={`composer-toggle-pill${requirePlanApproval ? " is-active" : ""}`}
              aria-pressed={requirePlanApproval}
              onClick={togglePlanApproval}
              title="Pause after supervisor planning so you can edit or re-plan tasks before any tools run."
            >
              {requirePlanApproval ? (
                <CheckSquare aria-hidden="true" className="trigger-icon" />
              ) : (
                <Square aria-hidden="true" className="trigger-icon" />
              )}
              <span>Approve plan</span>
            </button>

            <button
              type="button"
              className={`composer-toggle-pill${guardrailsOpen || guardrailCount > 0 ? " is-active" : ""}`}
              aria-expanded={guardrailsOpen}
              onClick={() => setGuardrailsOpen((open) => !open)}
              title="Restrict which domains researchers may fetch."
            >
              <Shield aria-hidden="true" className="trigger-icon" />
              <span>{guardrailCount > 0 ? `Guardrails (${guardrailCount})` : "Guardrails"}</span>
            </button>

            <button
              type="button"
              className={`composer-toggle-pill${seedsOpen || attachedSeedCount > 0 ? " is-active" : ""}`}
              aria-expanded={seedsOpen}
              onClick={() => setSeedsOpen((open) => !open)}
              title="Attach seed URLs or upload PDF/Markdown documents to ground this run."
            >
              <Paperclip aria-hidden="true" className="trigger-icon" />
              <span>{attachedSeedCount > 0 ? `Seeds (${attachedSeedCount})` : "Seeds"}</span>
            </button>
          </div>

          <div className="composer-submit-group">
            {question.length > 0 ? (
              <span className="char-count meta">{question.length}</span>
            ) : null}
            <Button
              className="btn btn-primary composer-submit"
              onClick={() => submit()}
              pendingAnnouncement="Starting research"
              type="button"
            >
              <span data-show="idle">
                Start research
                <ArrowRight aria-hidden="true" />
              </span>
              <span data-show="pending">Starting…</span>
            </Button>
          </div>
        </div>

        {guardrailsOpen ? (
          <div className="composer-guardrails">
            <label className="guardrail-field">
              <span className="meta-label">Allowed domains</span>
              <input
                type="text"
                className="plan-input"
                value={allowedDomainsText}
                onChange={(event) => setAllowedDomainsText(event.target.value)}
                placeholder="e.g. postgresql.org, arxiv.org"
              />
            </label>
            <label className="guardrail-field">
              <span className="meta-label">Blocked domains</span>
              <input
                type="text"
                className="plan-input"
                value={blockedDomainsText}
                onChange={(event) => setBlockedDomainsText(event.target.value)}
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
                <button type="button" className="btn" onClick={addSeedUrls}>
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
                  void uploadSeedFiles(event.target.files);
                  event.target.value = "";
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
                Seed sources are fetched or ingested with the run and cited alongside web results.
              </p>
            )}
            {seedError ? (
              <p role="alert" className="plan-validation-error">
                {seedError}
              </p>
            ) : null}
          </div>
        ) : null}
      </form>

      {feedback ? (
        <div
          id="composer-error"
          role="alert"
          className={`composer-feedback composer-feedback--${feedback.tone}`}
        >
          <div className="composer-feedback-head">
            <AlertCircle aria-hidden="true" className="composer-feedback-icon" />
            <div className="composer-feedback-body">
              <strong className="composer-feedback-title">{feedback.title}</strong>
              <p className="composer-feedback-message">{feedback.message}</p>
            </div>
          </div>
          {feedback.suggestion ? (
            <div className="composer-feedback-suggestion">
              <span className="composer-suggestion-text">{feedback.suggestion}</span>
              <button
                type="button"
                className="composer-suggestion-btn"
                onClick={() => applyStarter(feedback.suggestion!)}
              >
                <Sparkles aria-hidden="true" />
                <span>Use suggested question</span>
              </button>
            </div>
          ) : null}
          {feedback.tone === "billing" && feedback.actionHref ? (
            <div className="composer-feedback-suggestion">
              <span className="composer-suggestion-text">
                Your draft question is preserved above so you can continue right after updating your plan.
              </span>
              <Link href={feedback.actionHref} className="btn btn-primary btn-sm">
                {feedback.actionLabel ?? "Upgrade plan"}
                <ArrowRight aria-hidden="true" width={13} height={13} />
              </Link>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="composer-hint-row">
          <p id="composer-hint" className="composer-hint" style={{ margin: 0 }}>
            Stronger models such as gpt-4.1 or gpt-4o produce deeper research plans and cited reports, with higher cost and latency. Press ⌘↵ to submit.
          </p>
          {usagePill ? (
            <Link href="/settings#billing" className="composer-quota-pill">
              {usagePill}
            </Link>
          ) : null}
        </div>
      )}

      <div className="starter-strip" aria-label="Suggested research questions">
        {starterPrompts.map((prompt) => (
          <button
            key={prompt}
            type="button"
            className="starter-chip"
            onClick={() => applyStarter(prompt)}
          >
            <span>{prompt}</span>
            <ArrowUpRight aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  );
}
