import { createLocalStorage, createPreference } from "@ui-sdk/core";

export type ThemeMode = "light" | "dark";
export type SidebarMode = "expanded" | "collapsed";

export const themePreference = createPreference<ThemeMode>({
  values: ["light", "dark"],
  defaultValue: "light",
  attribute: "data-theme",
  global: true,
  storage: createLocalStorage("axiom-theme"),
});

export const sidebarPreference = createPreference<SidebarMode>({
  values: ["expanded", "collapsed"],
  defaultValue: "expanded",
  attribute: "data-sidebar",
  global: true,
  storage: createLocalStorage("axiom-sidebar"),
});

const PLAN_APPROVAL_KEY = "axiom-require-plan-approval";
const planApprovalListeners = new Set<() => void>();

export function subscribePlanApprovalPreference(onChange: () => void): () => void {
  planApprovalListeners.add(onChange);
  if (typeof window === "undefined") {
    return () => planApprovalListeners.delete(onChange);
  }
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === PLAN_APPROVAL_KEY) onChange();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    planApprovalListeners.delete(onChange);
    window.removeEventListener("storage", onStorage);
  };
}

export function readPlanApprovalPreference(): boolean {
  if (typeof window === "undefined") return true;
  try {
    const stored = window.localStorage.getItem(PLAN_APPROVAL_KEY);
    if (stored === "false") return false;
    return true;
  } catch {
    return true;
  }
}

export function writePlanApprovalPreference(enabled: boolean): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(PLAN_APPROVAL_KEY, enabled ? "true" : "false");
  } catch {
    /* Ignore storage quota / privacy mode errors. */
  }
  planApprovalListeners.forEach((listener) => listener());
}
