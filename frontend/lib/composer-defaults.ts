import type { ResearchTemplate } from "./research-templates";
import type {
  BillingSummary,
  GuardrailProfile,
  ModelId,
  RunConfig,
} from "./types";

export type ComposerDefaults = {
  depth: RunConfig["depth"];
  sources: RunConfig["sources"];
  budget: RunConfig["budget"];
  model: ModelId;
  requirePlanApproval: boolean;
  allowedDomains: string[];
  blockedDomains: string[];
  synthesisGuidance: string;
};

export type ClampedField = "model" | "budget" | "depth";

export const DEFAULT_COMPOSER_SETTINGS: ComposerDefaults = {
  depth: "standard",
  sources: "mixed",
  budget: "standard",
  model: "gpt-4o-mini",
  requirePlanApproval: true,
  allowedDomains: [],
  blockedDomains: [],
  synthesisGuidance: "",
};

const VALID_DEPTHS = new Set<RunConfig["depth"]>(["survey", "standard", "deep"]);
const VALID_SOURCES = new Set<RunConfig["sources"]>(["open-web", "primary", "mixed"]);
const VALID_BUDGETS = new Set<RunConfig["budget"]>(["tight", "standard", "extended"]);
const VALID_MODELS = new Set<ModelId>([
  "gpt-4o-mini",
  "gpt-4.1-mini",
  "gpt-4o",
  "gpt-4.1",
]);

const STORAGE_PREFIX = "axiom-composer-defaults:v1:";
const MAX_GUIDANCE_LENGTH = 1500;
const MAX_DOMAINS = 50;

function normalizeDomainList(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  const seen = new Set<string>();
  const cleaned: string[] = [];
  for (const item of raw) {
    if (typeof item !== "string") continue;
    const token = item.trim().toLowerCase().replace(/^\.+|\.+$/g, "");
    if (!token || seen.has(token)) continue;
    seen.add(token);
    cleaned.push(token);
    if (cleaned.length >= MAX_DOMAINS) break;
  }
  return cleaned;
}

export function sanitizeComposerDefaults(
  raw: unknown,
  fallback: Partial<ComposerDefaults> = {},
): ComposerDefaults {
  const base: ComposerDefaults = {
    ...DEFAULT_COMPOSER_SETTINGS,
    ...fallback,
    allowedDomains: [...(fallback.allowedDomains ?? DEFAULT_COMPOSER_SETTINGS.allowedDomains)],
    blockedDomains: [...(fallback.blockedDomains ?? DEFAULT_COMPOSER_SETTINGS.blockedDomains)],
  };
  if (!raw || typeof raw !== "object") {
    return base;
  }
  const record = raw as Record<string, unknown>;
  const depth =
    typeof record.depth === "string" && VALID_DEPTHS.has(record.depth as RunConfig["depth"])
      ? (record.depth as RunConfig["depth"])
      : base.depth;
  const sources =
    typeof record.sources === "string" && VALID_SOURCES.has(record.sources as RunConfig["sources"])
      ? (record.sources as RunConfig["sources"])
      : base.sources;
  const budget =
    typeof record.budget === "string" && VALID_BUDGETS.has(record.budget as RunConfig["budget"])
      ? (record.budget as RunConfig["budget"])
      : base.budget;
  const model =
    typeof record.model === "string" && VALID_MODELS.has(record.model as ModelId)
      ? (record.model as ModelId)
      : base.model;
  const requirePlanApproval =
    typeof record.requirePlanApproval === "boolean"
      ? record.requirePlanApproval
      : base.requirePlanApproval;
  const allowedDomains = Array.isArray(record.allowedDomains)
    ? normalizeDomainList(record.allowedDomains)
    : base.allowedDomains;
  const blockedDomains = Array.isArray(record.blockedDomains)
    ? normalizeDomainList(record.blockedDomains)
    : base.blockedDomains;
  const synthesisGuidance =
    typeof record.synthesisGuidance === "string"
      ? record.synthesisGuidance.trim().slice(0, MAX_GUIDANCE_LENGTH)
      : base.synthesisGuidance;

  return {
    depth,
    sources,
    budget,
    model,
    requirePlanApproval,
    allowedDomains,
    blockedDomains,
    synthesisGuidance,
  };
}

function pickFallbackModel(requested: ModelId, allowed: readonly ModelId[]): ModelId {
  if (allowed.length === 0) return DEFAULT_COMPOSER_SETTINGS.model;
  if (requested === "gpt-4.1" && allowed.includes("gpt-4.1-mini")) return "gpt-4.1-mini";
  if (requested === "gpt-4o" && allowed.includes("gpt-4o-mini")) return "gpt-4o-mini";
  if (allowed.includes("gpt-4o-mini")) return "gpt-4o-mini";
  return allowed[0];
}

function pickFallbackBudget(
  allowed: readonly RunConfig["budget"][],
): RunConfig["budget"] {
  if (allowed.includes("standard")) return "standard";
  if (allowed.includes("tight")) return "tight";
  return allowed[0] ?? DEFAULT_COMPOSER_SETTINGS.budget;
}

function pickFallbackDepth(
  allowed: readonly RunConfig["depth"][],
): RunConfig["depth"] {
  if (allowed.includes("standard")) return "standard";
  if (allowed.includes("survey")) return "survey";
  return allowed[0] ?? DEFAULT_COMPOSER_SETTINGS.depth;
}

export function clampComposerDefaults(
  input: ComposerDefaults,
  summary: BillingSummary | null,
): { defaults: ComposerDefaults; clampedFields: ClampedField[] } {
  const next: ComposerDefaults = {
    ...input,
    allowedDomains: [...input.allowedDomains],
    blockedDomains: [...input.blockedDomains],
  };
  if (!summary || !summary.billingEnabled || summary.usage.unlimited) {
    return { defaults: next, clampedFields: [] };
  }

  const clampedFields: ClampedField[] = [];
  const { allowedModels, allowedBudgets, allowedDepths } = summary.entitlements;

  if (allowedModels.length > 0 && !allowedModels.includes(next.model)) {
    next.model = pickFallbackModel(next.model, allowedModels);
    clampedFields.push("model");
  }
  if (allowedBudgets.length > 0 && !allowedBudgets.includes(next.budget)) {
    next.budget = pickFallbackBudget(allowedBudgets);
    clampedFields.push("budget");
  }
  if (allowedDepths.length > 0 && !allowedDepths.includes(next.depth)) {
    next.depth = pickFallbackDepth(allowedDepths);
    clampedFields.push("depth");
  }

  return { defaults: next, clampedFields };
}

export function applyTemplateToComposerDefaults(
  current: ComposerDefaults,
  template: ResearchTemplate,
  summary: BillingSummary | null,
): { defaults: ComposerDefaults; clampedFields: ClampedField[] } {
  const merged: ComposerDefaults = {
    ...current,
    depth: template.depth,
    sources: template.sources,
    budget: template.budget,
    requirePlanApproval: template.requirePlanApproval,
    allowedDomains: [...template.allowedDomains],
    blockedDomains: [...template.blockedDomains],
    synthesisGuidance: template.synthesisGuidance,
  };
  return clampComposerDefaults(merged, summary);
}

export function applyProfileToComposerDefaults(
  current: ComposerDefaults,
  profile: GuardrailProfile,
  summary: BillingSummary | null,
): { defaults: ComposerDefaults; clampedFields: ClampedField[] } {
  const merged: ComposerDefaults = {
    depth: profile.defaultDepth ?? current.depth,
    sources: profile.defaultSources ?? current.sources,
    budget: profile.defaultBudget ?? current.budget,
    model: profile.defaultModel ?? current.model,
    requirePlanApproval:
      profile.requirePlanApproval !== null
        ? profile.requirePlanApproval
        : current.requirePlanApproval,
    allowedDomains: [...profile.allowedDomains],
    blockedDomains: [...profile.blockedDomains],
    synthesisGuidance: profile.synthesisGuidance ?? "",
  };
  return clampComposerDefaults(merged, summary);
}

export function composerDefaultsStorageKey(userId?: string | null): string {
  const trimmed = userId?.trim();
  return `${STORAGE_PREFIX}${trimmed ? trimmed : "guest"}`;
}

export function readComposerDefaults(
  storage: Pick<Storage, "getItem"> | null | undefined,
  userId?: string | null,
  fallback?: Partial<ComposerDefaults>,
): ComposerDefaults {
  if (!storage) return sanitizeComposerDefaults(null, fallback);
  try {
    const raw = storage.getItem(composerDefaultsStorageKey(userId));
    if (!raw) return sanitizeComposerDefaults(null, fallback);
    const parsed: unknown = JSON.parse(raw);
    return sanitizeComposerDefaults(parsed, fallback);
  } catch {
    return sanitizeComposerDefaults(null, fallback);
  }
}

export function writeComposerDefaults(
  storage: Pick<Storage, "setItem"> | null | undefined,
  defaults: ComposerDefaults,
  userId?: string | null,
): void {
  if (!storage) return;
  try {
    const clean = sanitizeComposerDefaults(defaults);
    storage.setItem(composerDefaultsStorageKey(userId), JSON.stringify(clean));
  } catch {
    /* Ignore storage quota or privacy-mode errors. */
  }
}

const defaultsListeners = new Set<() => void>();
const snapshotCache = new Map<string, { raw: string | null; value: ComposerDefaults }>();

export function getServerComposerDefaultsSnapshot(): ComposerDefaults {
  return DEFAULT_COMPOSER_SETTINGS;
}

export function getComposerDefaultsSnapshot(userId?: string | null): ComposerDefaults {
  if (typeof window === "undefined") return DEFAULT_COMPOSER_SETTINGS;
  const key = composerDefaultsStorageKey(userId);
  let raw: string | null = null;
  let legacyApproval: string | null = null;
  try {
    raw = window.localStorage.getItem(key);
    if (raw === null) {
      legacyApproval = window.localStorage.getItem("axiom-require-plan-approval");
    }
  } catch {
    return DEFAULT_COMPOSER_SETTINGS;
  }
  const cacheToken = raw !== null ? `v1:${raw}` : `legacy:${legacyApproval ?? "true"}`;
  const cached = snapshotCache.get(key);
  if (cached && cached.raw === cacheToken) {
    return cached.value;
  }
  let value: ComposerDefaults;
  if (raw !== null) {
    try {
      value = sanitizeComposerDefaults(JSON.parse(raw));
    } catch {
      value = DEFAULT_COMPOSER_SETTINGS;
    }
  } else {
    value = sanitizeComposerDefaults(null, {
      requirePlanApproval: legacyApproval !== "false",
    });
  }
  snapshotCache.set(key, { raw: cacheToken, value });
  return value;
}

export function subscribeComposerDefaults(
  userId: string | null | undefined,
  onChange: () => void,
): () => void {
  defaultsListeners.add(onChange);
  if (typeof window === "undefined") {
    return () => defaultsListeners.delete(onChange);
  }
  const key = composerDefaultsStorageKey(userId);
  const onStorage = (event: StorageEvent) => {
    if (
      event.key === null ||
      event.key === key ||
      event.key === "axiom-require-plan-approval"
    ) {
      snapshotCache.delete(key);
      onChange();
    }
  };
  window.addEventListener("storage", onStorage);
  return () => {
    defaultsListeners.delete(onChange);
    window.removeEventListener("storage", onStorage);
  };
}

export function persistComposerDefaults(
  userId: string | null | undefined,
  next: ComposerDefaults,
): void {
  if (typeof window === "undefined") return;
  const clean = sanitizeComposerDefaults(next);
  const key = composerDefaultsStorageKey(userId);
  const serialized = JSON.stringify(clean);
  try {
    window.localStorage.setItem(key, serialized);
    window.localStorage.setItem(
      "axiom-require-plan-approval",
      clean.requirePlanApproval ? "true" : "false",
    );
  } catch {
    /* Ignore storage quota or privacy-mode errors. */
  }
  snapshotCache.set(key, { raw: `v1:${serialized}`, value: clean });
  defaultsListeners.forEach((listener) => listener());
}
