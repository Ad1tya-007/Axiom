"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { LogOut, Menu, Moon, Sun, X } from "lucide-react";
import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerTitle, DrawerTrigger } from "@ui-sdk/react/drawer";
import { usePreference } from "@ui-sdk/react/preferences";
import { useState } from "react";
import { CommandPalette } from "@/components/shell/CommandPalette";
import { Mark } from "@/components/shell/Mark";
import { primaryNav, settingsNav } from "@/components/shell/nav";
import { useAuth } from "@/lib/auth";
import { getVisibleNavItems, userDisplayName, userInitials } from "@/lib/auth-helpers";
import { themePreference } from "@/lib/preferences";
import { useWorkspace } from "@/lib/workspace";
import { formatPromptSnippet } from "@/lib/run-notifications";
import type { Run } from "@/lib/types";
import { formatBadgeCount, pendingReviewNavHref } from "@/lib/workspace-inbox";

export function TopBar() {
  const pathname = usePathname();
  const { user, isAdmin, logout } = useAuth();
  const { getRun, notice, health, pendingReviewCount, pendingReviewRuns } = useWorkspace();
  const reviewNavHref = pendingReviewNavHref(pendingReviewRuns);
  const { value: theme } = usePreference(themePreference);
  const showDemo = health?.demoMode !== false;
  const [navOpen, setNavOpen] = useState(false);
  const runMatch = pathname.match(/^\/runs\/([^/]+)/);
  const run = runMatch ? getRun(decodeURIComponent(runMatch[1])) : undefined;
  const crumbs = breadcrumb(pathname, run);
  const isHome = pathname === "/research";
  const isDark = theme === "dark";
  const visiblePrimaryNav = getVisibleNavItems(primaryNav, user);

  return (
    <header className={`topbar${isHome ? " topbar-quiet" : ""}`}>
      <Drawer open={navOpen} onOpenChange={setNavOpen} side="left">
        <DrawerTrigger className="icon-button mobile-only" aria-label="Open navigation">
          <Menu aria-hidden="true" />
        </DrawerTrigger>
        <DrawerBackdrop />
        <DrawerContent className="mobile-nav-drawer">
          <DrawerTitle className="sr-only">Navigation</DrawerTitle>
          <div className="drawer-header-row" style={{ marginBottom: 12 }}>
            <Link href="/research" className="brand" onClick={() => setNavOpen(false)}>
              <Mark className="brand-mark" />
              <span className="brand-copy">
                <span className="brand-name">axiom</span>
              </span>
            </Link>
            <DrawerClose className="icon-button" aria-label="Close navigation">
              <X aria-hidden="true" />
            </DrawerClose>
          </div>
          <nav className="nav-list" aria-label="Mobile">
            {[...visiblePrimaryNav, settingsNav].map((item) => {
              const count = item.badgeKey === "pendingReviews" ? pendingReviewCount : 0;
              const badgeText = formatBadgeCount(count);
              const reviewBadge = Boolean(badgeText && item.badgeKey === "pendingReviews");
              return (
                <div key={item.href} className="nav-item">
                  <Link
                    href={item.href}
                    className="nav-link"
                    aria-current={item.match(pathname) ? "page" : undefined}
                    onClick={() => setNavOpen(false)}
                  >
                    <item.icon aria-hidden="true" />
                    <span className="nav-link-label">{item.label}</span>
                  </Link>
                  {reviewBadge ? (
                    <Link
                      href={reviewNavHref}
                      className="nav-badge nav-badge-link"
                      aria-label={`${count} ${count === 1 ? "run" : "runs"} awaiting review`}
                      onClick={() => setNavOpen(false)}
                    >
                      {badgeText}
                    </Link>
                  ) : badgeText ? (
                    <span className="nav-badge" aria-hidden="true">
                      {badgeText}
                    </span>
                  ) : null}
                </div>
              );
            })}
          </nav>
          <div className="sidebar-foot" style={{ marginTop: "auto", paddingTop: 16 }}>
            <button
              type="button"
              className="nav-link sidebar-action-btn"
              onClick={() => themePreference.set(isDark ? "light" : "dark")}
            >
              {isDark ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
              <span>{isDark ? "Light mode" : "Dark mode"}</span>
            </button>
            {user ? (
              <div className="sidebar-account" style={{ marginTop: 4 }}>
                <Link
                  href="/settings"
                  className="sidebar-account-link"
                  onClick={() => setNavOpen(false)}
                >
                  <span className="account-avatar" aria-hidden="true">
                    {userInitials(user)}
                  </span>
                  <span className="sidebar-account-copy">
                    <span className="sidebar-account-name-row">
                      <span className="sidebar-account-name">{userDisplayName(user)}</span>
                      {isAdmin ? <span className="role-pill role-pill-admin">Admin</span> : null}
                    </span>
                    <span className="sidebar-account-email">{user.email}</span>
                  </span>
                </Link>
                <button
                  type="button"
                  className="icon-button sidebar-logout-btn"
                  aria-label="Sign out"
                  onClick={() => {
                    setNavOpen(false);
                    void logout();
                  }}
                >
                  <LogOut aria-hidden="true" width={14} height={14} />
                </button>
              </div>
            ) : null}
            {showDemo ? (
              <p className="demo-chip" style={{ marginTop: 4 }}>
                <span className="demo-dot" aria-hidden="true" />
                <span className="demo-chip-copy">
                  <span className="demo-chip-title">Demo mode</span>
                  <span className="demo-chip-sub">Simulated providers</span>
                </span>
              </p>
            ) : null}
          </div>
        </DrawerContent>
      </Drawer>

      <nav className="crumbs" aria-label="Breadcrumb">
        {crumbs.map((crumb, index) => (
          <span key={crumb.href} style={{ display: "inline-flex", alignItems: "center", gap: 6, minWidth: 0 }}>
            {index > 0 ? <span className="crumb-sep" aria-hidden="true">/</span> : null}
            {index === crumbs.length - 1 ? (
              <span
                aria-current="page"
                title={"title" in crumb ? crumb.title : undefined}
                style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
              >
                {crumb.label}
              </span>
            ) : (
              <Link href={crumb.href} title={"title" in crumb ? crumb.title : undefined}>
                {crumb.label}
              </Link>
            )}
          </span>
        ))}
      </nav>

      <div className="topbar-spacer" />

      {showDemo ? (
        <span className="sample-pill" title="Demo mode — simulated providers">
          <span className="demo-dot" aria-hidden="true" />
          Demo
        </span>
      ) : null}
      <CommandPalette />
      {notice ? <div className="notice-toast" role="status">{notice}</div> : null}
    </header>
  );
}

function breadcrumb(pathname: string, run?: Run) {
  if (pathname === "/research") return [{ href: "/research", label: "Research" }];
  if (pathname === "/runs") return [{ href: "/runs", label: "Runs" }];
  if (pathname.startsWith("/runs/") && pathname.endsWith("/report") && run) {
    const question = formatPromptSnippet(run.question, 48);
    return [
      { href: "/runs", label: "Runs" },
      { href: `/runs/${run.id}`, label: question, title: run.question },
      { href: pathname, label: "Report" },
    ];
  }
  if (pathname.startsWith("/runs/") && pathname.endsWith("/review") && run) {
    const question = formatPromptSnippet(run.question, 48);
    return [
      { href: "/runs", label: "Runs" },
      { href: `/runs/${run.id}`, label: question, title: run.question },
      { href: pathname, label: "Review" },
    ];
  }
  if (pathname.startsWith("/runs/") && pathname.endsWith("/compare") && run) {
    const question = formatPromptSnippet(run.question, 48);
    return [
      { href: "/runs", label: "Runs" },
      { href: `/runs/${run.id}`, label: question, title: run.question },
      { href: pathname, label: "Compare" },
    ];
  }
  if (pathname.startsWith("/runs/") && run) {
    const question = formatPromptSnippet(run.question, 48);
    return [
      { href: "/runs", label: "Runs" },
      { href: `/runs/${run.id}`, label: "Execution" },
      { href: pathname, label: question, title: run.question },
    ];
  }
  if (pathname.startsWith("/runs/")) {
    return [
      { href: "/runs", label: "Runs" },
      {
        href: pathname,
        label: pathname.endsWith("/report")
          ? "Report"
          : pathname.endsWith("/review")
            ? "Review"
            : pathname.endsWith("/compare")
              ? "Compare"
              : "Run",
      },
    ];
  }
  if (pathname.startsWith("/evaluations")) return [{ href: "/evaluations", label: "Evaluations" }];
  if (pathname.startsWith("/admin/guardrails")) {
    return [{ href: "/admin/guardrails", label: "Guardrails" }];
  }
  if (pathname.startsWith("/admin/billing")) {
    return [{ href: "/admin/billing", label: "Billing Audit" }];
  }
  if (pathname.startsWith("/settings")) return [{ href: "/settings", label: "Settings" }];
  return [{ href: "/research", label: "Axiom" }];
}
