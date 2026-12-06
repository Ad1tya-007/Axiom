import { Gauge, Search, Settings, Waypoints } from "lucide-react";

export const primaryNav = [
  { href: "/", label: "Research", icon: Search, match: (path: string) => path === "/" },
  { href: "/runs", label: "Runs", icon: Waypoints, match: (path: string) => path.startsWith("/runs") },
  {
    href: "/evaluations",
    label: "Evaluations",
    icon: Gauge,
    match: (path: string) => path.startsWith("/evaluations"),
  },
] as const;

export const settingsNav = {
  href: "/settings",
  label: "Settings",
  icon: Settings,
  match: (path: string) => path.startsWith("/settings"),
};
