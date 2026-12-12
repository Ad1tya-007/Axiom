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
