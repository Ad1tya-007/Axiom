import { Gauge, Search, Settings, Waypoints, type LucideIcon } from "lucide-react";

export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  match: (path: string) => boolean;
};

export const primaryNav: readonly NavItem[] = [
  {
    href: "/research",
    label: "Research",
    icon: Search,
    match: (path: string) => path === "/research" || path.startsWith("/research/"),
  },
  {
    href: "/runs",
    label: "Runs",
    icon: Waypoints,
    match: (path: string) => path.startsWith("/runs"),
  },
  {
    href: "/evaluations",
    label: "Evaluations",
    icon: Gauge,
    adminOnly: true,
    match: (path: string) => path.startsWith("/evaluations"),
  },
];

export const settingsNav: NavItem = {
  href: "/settings",
  label: "Settings",
  icon: Settings,
  match: (path: string) => path.startsWith("/settings"),
};
