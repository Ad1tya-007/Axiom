"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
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
  Trash2,
  X,
} from "lucide-react";
import { ComposerCostPreview } from "@/features/research/ComposerCostPreview";
import { extractSeedDocument, getBillingSummary } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  buildComposerPreview,
  isBudgetLockedForBilling,
  isModelLockedForBilling,
} from "@/lib/billing";
import {
  applyProfileToComposerDefaults,
  applyTemplateToComposerDefaults,
  clampComposerDefaults,
  getComposerDefaultsSnapshot,
  getServerComposerDefaultsSnapshot,
  persistComposerDefaults,
  subscribeComposerDefaults,
  type ComposerDefaults,
} from "@/lib/composer-defaults";
import { modelOptions, parseDomainInput } from "@/lib/formatters";
import {
  formatRejectionFeedback,
  validateComposerPrompt,
  type PromptFeedback,
} from "@/lib/prompt-guard";
import {
  RESEARCH_TEMPLATES,
  findResearchTemplate,
  type ResearchTemplate,
} from "@/lib/research-templates";
import {
  MAX_SEED_DOCUMENTS,
  SEED_FILE_ACCEPT,
  formatSeedCharCount,
  parseSeedUrlInput,
  seedCount,
  validateSeedFile,
} from "@/lib/seed-sources";
import { composerConfigFromRun } from "@/lib/run-actions";
import type {
  BillingSummary,
  GuardrailProfile,
  ModelId,
  Run,
  RunConfig,
  SeedDocument,
} from "@/lib/types";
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

function domainsToText(domains: string[]): string {
  return domains.join(", ");
}

export function PromptComposer({
  showTemplates = true,
}: {
  showTemplates?: boolean;
}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rerunId = searchParams.get("rerun");
  const { status: authStatus, user } = useAuth();
  const {
    startRun,
    loadRun,
    profiles,
    saveGuardrailProfile,
    editGuardrailProfile,
    removeGuardrailProfile,
  } = useWorkspace();
  const userId = user?.id ?? null;
  const storedDefaults = useSyncExternalStore(
    (onChange) => subscribeComposerDefaults(userId, onChange),
    () => getComposerDefaultsSnapshot(userId),
    getServerComposerDefaultsSnapshot,
  );

  const [question, setQuestion] = useState("");
  const [allowedDraft, setAllowedDraft] = useState<string | null>(null);
  const [blockedDraft, setBlockedDraft] = useState<string | null>(null);
  const [guidanceDraft, setGuidanceDraft] = useState<string | null>(null);
  const [draftOwnerId, setDraftOwnerId] = useState<string | null>(userId);
  const [guardrailsForced, setGuardrailsForced] = useState<boolean | null>(null);
  const [activeTemplateId, setActiveTemplateId] = useState<string | null>(null);
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [profileName, setProfileName] = useState("");
  const [profileNotice, setProfileNotice] = useState("");
  const [profileError, setProfileError] = useState("");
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

  if (draftOwnerId !== userId) {
    setDraftOwnerId(userId);
    setAllowedDraft(null);
    setBlockedDraft(null);
    setGuidanceDraft(null);
    setGuardrailsForced(null);
  }

  const depth = storedDefaults.depth;
  const sources = storedDefaults.sources;
  const budget = storedDefaults.budget;
  const model = storedDefaults.model;
  const requirePlanApproval = storedDefaults.requirePlanApproval;
  const allowedDomainsText =
    allowedDraft ?? domainsToText(storedDefaults.allowedDomains);
  const blockedDomainsText =
    blockedDraft ?? domainsToText(storedDefaults.blockedDomains);
  const synthesisGuidance = guidanceDraft ?? storedDefaults.synthesisGuidance;
  const hasStoredGuardrails =
    storedDefaults.allowedDomains.length > 0 ||
    storedDefaults.blockedDomains.length > 0 ||
    Boolean(storedDefaults.synthesisGuidance);
  const guardrailsOpen = guardrailsForced ?? hasStoredGuardrails;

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
    if (!billingSummary) return;
    const current = getComposerDefaultsSnapshot(userId);
    const { defaults, clampedFields } = clampComposerDefaults(
      current,
      billingSummary,
    );
    if (clampedFields.length === 0) return;
    persistComposerDefaults(userId, defaults);
  }, [billingSummary, userId]);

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
        persistComposerDefaults(userId, {
          depth: config.depth,
          sources: config.sources,
          budget: config.budget,
          model: config.model ?? "gpt-4o-mini",
          requirePlanApproval:
            typeof config.requirePlanApproval === "boolean"
              ? config.requirePlanApproval
              : true,
          allowedDomains: config.allowedDomains ?? [],
          blockedDomains: config.blockedDomains ?? [],
          synthesisGuidance: config.synthesisGuidance ?? "",
        });
        setQuestion(loaded.question);
        setAllowedDraft(null);
        setBlockedDraft(null);
        setGuidanceDraft(null);
        setSeedUrls(config.seedUrls ?? []);
        setSeedDocuments(config.seedDocuments ?? []);
        setSeedUrlText("");
        setSeedError("");
        if ((config.seedUrls?.length ?? 0) + (config.seedDocuments?.length ?? 0) > 0) {
          setSeedsOpen(true);
        }
        if (
          (config.allowedDomains?.length ?? 0) + (config.blockedDomains?.length ?? 0) > 0 ||
          Boolean(config.synthesisGuidance)
        ) {
          setGuardrailsForced(true);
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
  }, [loadRun, rerunId, userId]);

  const allowedCount = parseDomainInput(allowedDomainsText).length;
  const blockedCount = parseDomainInput(blockedDomainsText).length;
  const guardrailCount = allowedCount + blockedCount;
  const attachedSeedCount = seedCount(seedUrls, seedDocuments);
  const preview = buildComposerPreview({
    depth,
    model,
    budget,
    seedCount: attachedSeedCount,
    summary: billingSummary,
    startLabel: "Start research",
  });
  const selectedProfile = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId) ?? null,
    [profiles, selectedProfileId],
  );

  function currentSettings(): ComposerDefaults {
    return {
      depth,
      sources,
      budget,
      model,
      requirePlanApproval,
      allowedDomains: parseDomainInput(allowedDomainsText),
      blockedDomains: parseDomainInput(blockedDomainsText),
      synthesisGuidance,
    };
  }

  function persistSettings(next: ComposerDefaults) {
    persistComposerDefaults(userId, next);
  }

  function applySettings(next: ComposerDefaults) {
    persistSettings(next);
    setAllowedDraft(null);
    setBlockedDraft(null);
    setGuidanceDraft(null);
    if (
      next.allowedDomains.length > 0 ||
      next.blockedDomains.length > 0 ||
      next.synthesisGuidance
    ) {
      setGuardrailsForced(true);
    }
  }

  function applyTemplate(template: ResearchTemplate) {
    const { defaults } = applyTemplateToComposerDefaults(
      currentSettings(),
      template,
      billingSummary,
    );
    applySettings(defaults);
    setActiveTemplateId(template.id);
    setSelectedProfileId("");
    if (!question.trim()) {
      setQuestion(template.samplePrompt);
    }
    setFeedback(null);
  }

  useEffect(() => {
    const onApply = (event: Event) => {
      const detail = (event as CustomEvent<string>).detail;
      const template = findResearchTemplate(detail);
      if (!template) return;
      const { defaults } = applyTemplateToComposerDefaults(
        {
          depth: storedDefaults.depth,
          sources: storedDefaults.sources,
          budget: storedDefaults.budget,
          model: storedDefaults.model,
          requirePlanApproval: storedDefaults.requirePlanApproval,
          allowedDomains: storedDefaults.allowedDomains,
          blockedDomains: storedDefaults.blockedDomains,
          synthesisGuidance: storedDefaults.synthesisGuidance,
        },
        template,
        billingSummary,
      );
      persistComposerDefaults(userId, defaults);
      setAllowedDraft(null);
      setBlockedDraft(null);
      setGuidanceDraft(null);
      setGuardrailsForced(true);
      setActiveTemplateId(template.id);
      setSelectedProfileId("");
      setQuestion((currentQuestion) => currentQuestion.trim() || template.samplePrompt);
      setFeedback(null);
    };
    window.addEventListener("axiom-apply-research-template", onApply);
    return () => window.removeEventListener("axiom-apply-research-template", onApply);
  }, [billingSummary, storedDefaults, userId]);

  function applyProfile(profile: GuardrailProfile) {
    const { defaults } = applyProfileToComposerDefaults(
      currentSettings(),
      profile,
      billingSummary,
    );
    applySettings(defaults);
    setSelectedProfileId(profile.id);
    setActiveTemplateId(null);
    setProfileName(profile.name);
    setProfileError("");
    setProfileNotice(`Applied “${profile.name}”.`);
  }

  function togglePlanApproval() {
    persistSettings({
      ...currentSettings(),
      requirePlanApproval: !requirePlanApproval,
    });
  }

  async function submit() {
    if (preview.primaryAction.blocksSubmit) {
      if (preview.primaryAction.href) {
        router.push(preview.primaryAction.href);
      }
      return Promise.resolve();
    }
    const clientIssue = validateComposerPrompt(question);
    if (clientIssue) {
      setFeedback(clientIssue);
      return Promise.resolve();
    }
    const trimmed = question.trim();
    const allowedDomains = parseDomainInput(allowedDomainsText);
    const blockedDomains = parseDomainInput(blockedDomainsText);
    const guidance = synthesisGuidance.trim();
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
      ...(guidance ? { synthesisGuidance: guidance } : {}),
    };
    persistSettings({
      ...currentSettings(),
      allowedDomains,
      blockedDomains,
      synthesisGuidance: guidance,
    });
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

  async function handleSaveProfile() {
    const name = profileName.trim();
    if (!name) {
      setProfileError("Name this profile before saving.");
      return;
    }
    setProfileError("");
    try {
      const created = await saveGuardrailProfile({
        name,
        allowedDomains: parseDomainInput(allowedDomainsText),
        blockedDomains: parseDomainInput(blockedDomainsText),
        defaultDepth: depth,
        defaultSources: sources,
        defaultBudget: budget,
        defaultModel: model,
        requirePlanApproval,
        synthesisGuidance: synthesisGuidance.trim() || null,
      });
      setSelectedProfileId(created.id);
      setProfileNotice(`Saved “${created.name}”.`);
    } catch (caught) {
      setProfileError(caught instanceof Error ? caught.message : "Could not save profile.");
    }
  }

  async function handleUpdateProfile() {
    if (!selectedProfile) return;
    setProfileError("");
    try {
      const updated = await editGuardrailProfile(selectedProfile.id, {
        name: profileName.trim() || selectedProfile.name,
        allowedDomains: parseDomainInput(allowedDomainsText),
        blockedDomains: parseDomainInput(blockedDomainsText),
        defaultDepth: depth,
        defaultSources: sources,
        defaultBudget: budget,
        defaultModel: model,
        requirePlanApproval,
        synthesisGuidance: synthesisGuidance.trim() || null,
      });
      setProfileName(updated.name);
      setProfileNotice(`Updated “${updated.name}”.`);
    } catch (caught) {
      setProfileError(caught instanceof Error ? caught.message : "Could not update profile.");
    }
  }

  async function handleDeleteProfile() {
    if (!selectedProfile) return;
    setProfileError("");
    try {
      await removeGuardrailProfile(selectedProfile.id);
      setSelectedProfileId("");
      setProfileName("");
      setProfileNotice(`Deleted “${selectedProfile.name}”.`);
    } catch (caught) {
      setProfileError(caught instanceof Error ? caught.message : "Could not delete profile.");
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
      {showTemplates ? (
        <div className="template-strip" aria-label="Research templates">
          {RESEARCH_TEMPLATES.map((template) => (
            <button
              key={template.id}
              type="button"
              className={`template-chip${activeTemplateId === template.id ? " is-active" : ""}`}
              onClick={() => applyTemplate(template)}
              title={template.description}
            >
              <Sparkles aria-hidden="true" />
              <span>{template.title}</span>
            </button>
          ))}
        </div>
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
              <span className="composer-control-label" id="depth-label">Depth</span>
              <SegmentedControl
                aria-labelledby="depth-label"
                value={depth}
                onValueChange={(value) => {
                  if (!value) return;
                  persistSettings({
                    ...currentSettings(),
                    depth: value as RunConfig["depth"],
                  });
                }}
              >
                <SegmentedControlIndicator />
                <SegmentedControlItem value="survey">Survey</SegmentedControlItem>
                <SegmentedControlItem value="standard">Standard</SegmentedControlItem>
                <SegmentedControlItem value="deep">Deep</SegmentedControlItem>
              </SegmentedControl>
            </div>

            <div className="composer-select">
              <span className="composer-control-label" id="source-label">Sources</span>
              <Select
                value={sources}
                onValueChange={(value) => {
                  if (!value) return;
                  persistSettings({
                    ...currentSettings(),
                    sources: value as RunConfig["sources"],
                  });
                }}
              >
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
              <span className="composer-control-label" id="budget-label">Budget</span>
              <Select
                value={budget}
                onValueChange={(value) => {
                  if (!value) return;
                  persistSettings({
                    ...currentSettings(),
                    budget: value as RunConfig["budget"],
                  });
                }}
              >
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
              <span className="composer-control-label" id="model-label">Model</span>
              <Select
                value={model}
                onValueChange={(value) => {
                  if (!value) return;
                  persistSettings({
                    ...currentSettings(),
                    model: value as ModelId,
                  });
                }}
              >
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
              className={`composer-toggle-pill${guardrailsOpen || guardrailCount > 0 || synthesisGuidance ? " is-active" : ""}`}
              aria-expanded={guardrailsOpen}
              onClick={() => setGuardrailsForced(!guardrailsOpen)}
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
                pendingAnnouncement="Starting research"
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

        {guardrailsOpen ? (
          <div className="composer-guardrails">
            <div className="profile-toolbar">
              <label className="guardrail-field">
                <span className="meta-label">Saved profile</span>
                <select
                  className="plan-input"
                  value={selectedProfileId}
                  onChange={(event) => {
                    const id = event.target.value;
                    setSelectedProfileId(id);
                    const profile = profiles.find((item) => item.id === id);
                    if (profile) applyProfile(profile);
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
                <span className="meta-label">Profile name</span>
                <input
                  type="text"
                  className="plan-input"
                  value={profileName}
                  onChange={(event) => setProfileName(event.target.value)}
                  placeholder="e.g. Primary Docs Only"
                  maxLength={80}
                />
              </label>
              <div className="profile-actions">
                <button type="button" className="btn" onClick={() => void handleSaveProfile()}>
                  Save profile
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={!selectedProfile}
                  onClick={() => void handleUpdateProfile()}
                >
                  Update
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={!selectedProfile}
                  onClick={() => void handleDeleteProfile()}
                >
                  <Trash2 aria-hidden="true" className="btn-inline-icon" />
                  Delete
                </button>
              </div>
            </div>
            {profileError ? (
              <p className="profile-feedback profile-feedback--error" role="alert">
                {profileError}
              </p>
            ) : null}
            {profileNotice && !profileError ? (
              <p className="profile-feedback">{profileNotice}</p>
            ) : null}
            <label className="guardrail-field">
              <span className="meta-label">Allowed domains</span>
              <input
                type="text"
                className="plan-input"
                value={allowedDomainsText}
                onChange={(event) => {
                  const value = event.target.value;
                  setAllowedDraft(value);
                  persistSettings({
                    ...currentSettings(),
                    allowedDomains: parseDomainInput(value),
                  });
                }}
                onBlur={() => setAllowedDraft(null)}
                placeholder="e.g. postgresql.org, arxiv.org"
              />
            </label>
            <label className="guardrail-field">
              <span className="meta-label">Blocked domains</span>
              <input
                type="text"
                className="plan-input"
                value={blockedDomainsText}
                onChange={(event) => {
                  const value = event.target.value;
                  setBlockedDraft(value);
                  persistSettings({
                    ...currentSettings(),
                    blockedDomains: parseDomainInput(value),
                  });
                }}
                onBlur={() => setBlockedDraft(null)}
                placeholder="e.g. reddit.com, medium.com"
              />
            </label>
            <label className="guardrail-field guardrail-field--wide">
              <span className="meta-label">Synthesis guidance (optional)</span>
              <textarea
                className="plan-input plan-input--area"
                value={synthesisGuidance}
                onChange={(event) => {
                  const value = event.target.value;
                  setGuidanceDraft(value);
                  persistSettings({
                    ...currentSettings(),
                    synthesisGuidance: value,
                  });
                }}
                onBlur={() => setGuidanceDraft(null)}
                placeholder="Optional report emphasis, e.g. highlight failure modes and cite primary specs."
                rows={2}
                maxLength={1500}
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

        <ComposerCostPreview preview={preview} />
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
        <p id="composer-hint" className="composer-hint">
          Stronger models such as gpt-4.1 or gpt-4o produce deeper research plans and cited reports, with higher cost and latency. Press ⌘↵ to submit.
        </p>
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
