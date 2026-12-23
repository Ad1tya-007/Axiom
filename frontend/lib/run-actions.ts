import type { FollowUpContext, ModelId, Run, RunConfig } from "./types";

const DEPTHS = new Set(["survey", "standard", "deep"]);
const SOURCES = new Set(["open-web", "primary", "mixed"]);
const BUDGETS = new Set(["tight", "standard", "extended"]);
const MODELS = new Set(["gpt-4o-mini", "gpt-4.1-mini", "gpt-4o", "gpt-4.1"]);

export function rerunHref(runId: string): string {
  return `/research?rerun=${encodeURIComponent(runId)}`;
}

export function compareHref(runId: string, otherId: string): string {
  return `/runs/${encodeURIComponent(runId)}/compare?with=${encodeURIComponent(otherId)}`;
}

export function followUpAnchorId(): string {
  return "follow-up-composer";
}

export function scrollFollowUpComposerIntoView(): void {
  const target = document.getElementById(followUpAnchorId());
  if (!target) return;
  const scroller = target.closest(".page");
  if (scroller instanceof HTMLElement) {
    const top =
      target.getBoundingClientRect().top -
      scroller.getBoundingClientRect().top +
      scroller.scrollTop -
      12;
    scroller.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  } else {
    target.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  window.scrollTo(0, 0);
}

export function stripCitationTokens(text: string): string {
  return text.replace(/\{\{[^{}]+\}\}/g, "").replace(/\s+/g, " ").trim();
}

export function followUpDraftFromCallout(
  kind: "conflict" | "limitation",
  body: string,
  parentQuestion: string,
): string {
  const cleaned = stripCitationTokens(body);
  const clipped = cleaned.length > 420 ? `${cleaned.slice(0, 419).trimEnd()}…` : cleaned;
  const prefix =
    kind === "conflict"
      ? `Follow up on this disagreement from “${parentQuestion}”`
      : `Investigate this limitation from “${parentQuestion}”`;
  const draft = clipped ? `${prefix}: ${clipped}` : `${prefix}.`;
  return draft.slice(0, 4000);
}

export function composerConfigFromRun(config: Partial<RunConfig> | undefined): RunConfig {
  const depth = config?.depth && DEPTHS.has(config.depth) ? config.depth : "standard";
  const sources = config?.sources && SOURCES.has(config.sources) ? config.sources : "mixed";
  const budget = config?.budget && BUDGETS.has(config.budget) ? config.budget : "standard";
  const model =
    config?.model && MODELS.has(config.model) ? (config.model as ModelId) : "gpt-4o-mini";
  return {
    depth,
    sources,
    budget,
    model,
    requirePlanApproval: config?.requirePlanApproval,
    ...(config?.allowedDomains?.length ? { allowedDomains: [...config.allowedDomains] } : {}),
    ...(config?.blockedDomains?.length ? { blockedDomains: [...config.blockedDomains] } : {}),
    ...(config?.seedUrls?.length ? { seedUrls: [...config.seedUrls] } : {}),
    ...(config?.seedDocuments?.length ? { seedDocuments: [...config.seedDocuments] } : {}),
    ...(config?.synthesisGuidance ? { synthesisGuidance: config.synthesisGuidance } : {}),
  };
}

export function domainListToInput(domains: string[] | undefined): string {
  return (domains ?? []).join(", ");
}

export function followUpSeedSummary(context: FollowUpContext | undefined): string[] {
  if (!context) return [];
  const lines: string[] = [];
  if (context.parentSummary.trim()) lines.push(context.parentSummary.trim());
  for (const issue of context.unresolvedIssues) {
    if (issue.trim()) lines.push(issue.trim());
  }
  for (const limitation of context.limitations) {
    if (limitation.trim()) lines.push(limitation.trim());
  }
  return lines;
}

export function hasLineage(run: Pick<Run, "parentRunId" | "parentRun" | "followUps" | "followUpCount">): boolean {
  return Boolean(
    run.parentRunId ||
      run.parentRun ||
      (run.followUps && run.followUps.length > 0) ||
      (run.followUpCount != null && run.followUpCount > 0),
  );
}
