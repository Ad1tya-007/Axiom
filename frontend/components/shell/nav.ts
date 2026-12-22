import {
  CreditCard,
  Gauge,
  Search,
  Settings,
  ShieldAlert,
  Waypoints,
  type LucideIcon,
} from "lucide-react";

export type NavBadgeKey = "pendingReviews";

export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  badgeKey?: NavBadgeKey;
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
    badgeKey: "pendingReviews",
    match: (path: string) => path.startsWith("/runs"),
  },
  {
    href: "/evaluations",
    label: "Evaluations",
    icon: Gauge,
    adminOnly: true,
    match: (path: string) => path.startsWith("/evaluations"),
  },
  {
    href: "/admin/guardrails",
    label: "Guardrails",
    icon: ShieldAlert,
    adminOnly: true,
    match: (path: string) => path.startsWith("/admin/guardrails"),
  },
  {
    href: "/admin/billing",
    label: "Billing",
    icon: CreditCard,
    adminOnly: true,
    match: (path: string) => path.startsWith("/admin/billing"),
  },
];

export const settingsNav: NavItem = {
  href: "/settings",
  label: "Settings",
  icon: Settings,
  match: (path: string) => path.startsWith("/settings"),
};
