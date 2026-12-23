"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import { usePreference } from "@ui-sdk/react/preferences";
import { LogOut, Moon, PanelLeftClose, PanelLeftOpen, Plus, Sun } from "lucide-react";
import { Mark } from "@/components/shell/Mark";
import { primaryNav, settingsNav, type NavBadgeKey } from "@/components/shell/nav";
import { getBillingSummary } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { getVisibleNavItems, userDisplayName, userInitials } from "@/lib/auth-helpers";
import { sidebarPreference, themePreference } from "@/lib/preferences";
import { useWorkspace } from "@/lib/workspace";
import { formatBadgeCount, pendingReviewNavHref } from "@/lib/workspace-inbox";

export function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const { user, isAdmin, logout } = useAuth();
  const { health, pendingReviewCount, pendingReviewRuns } = useWorkspace();
  const reviewNavHref = pendingReviewNavHref(pendingReviewRuns);
  const [proBadge, setProBadge] = useState(false);

  useEffect(() => {
    if (!user || isAdmin) return;
    let active = true;
    getBillingSummary()
      .then((sum) => {
        if (!active) return;
        setProBadge(Boolean(sum.billingEnabled && sum.planTier === "pro"));
      })
      .catch(() => {
        if (active) setProBadge(false);
      });
    return () => {
      active = false;
    };
  }, [isAdmin, user]);

  const showProBadge = Boolean(user && !isAdmin && proBadge);
  const { value: theme } = usePreference(themePreference);
  const { value: sidebarMode } = usePreference(sidebarPreference);
  const showDemo = health?.demoMode !== false;

  const isDark = theme === "dark";
  const isCollapsed = sidebarMode === "collapsed";
  const visiblePrimaryNav = getVisibleNavItems(primaryNav, user);
  const displayName = userDisplayName(user);
  const initials = userInitials(user);

  function navBadgeCount(badgeKey?: NavBadgeKey): number {
    if (badgeKey === "pendingReviews") return pendingReviewCount;
    return 0;
  }

  function toggleTheme() {
    themePreference.set(isDark ? "light" : "dark");
  }

  function toggleSidebar() {
    sidebarPreference.set(isCollapsed ? "expanded" : "collapsed");
  }

  function startNewResearch() {
    if (pathname === "/research") {
      const input = document.getElementById("research-question");
      if (input instanceof HTMLTextAreaElement) {
        input.focus();
        input.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }
    router.push("/research");
  }

  return (
    <>
      <aside className="sidebar desktop-sidebar" aria-label="Primary">
        <div className="sidebar-head">
          <Link href="/research" className="brand">
            <Mark className="brand-mark" />
            <span className="brand-copy">
              <span className="brand-name">axiom</span>
            </span>
          </Link>
          <Tooltip>
            <TooltipTrigger
              type="button"
              className="icon-button sidebar-collapse-btn"
              onClick={toggleSidebar}
              aria-label="Collapse sidebar"
            >
              <PanelLeftClose aria-hidden="true" />
            </TooltipTrigger>
            <TooltipContent>Collapse sidebar</TooltipContent>
          </Tooltip>
        </div>

        <button
          type="button"
          className="new-thread-btn"
          onClick={startNewResearch}
        >
          <Plus aria-hidden="true" />
          <span>New Research</span>
        </button>

        <nav className="nav-list" aria-label="Workspace">
          {visiblePrimaryNav.map((item) => {
            const count = navBadgeCount(item.badgeKey);
            const badgeText = formatBadgeCount(count);
            const reviewBadge = Boolean(badgeText && item.badgeKey === "pendingReviews");
            return (
              <div key={item.href} className="nav-item">
                <Link
                  href={item.href}
                  className="nav-link"
                  aria-current={item.match(pathname) ? "page" : undefined}
                >
                  <item.icon aria-hidden="true" />
                  <span className="nav-link-label">{item.label}</span>
                </Link>
                {reviewBadge ? (
                  <Link
                    href={reviewNavHref}
                    className="nav-badge nav-badge-link"
                    aria-label={`${count} ${count === 1 ? "run" : "runs"} awaiting review`}
                    title={`${count} ${count === 1 ? "run" : "runs"} awaiting review`}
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

        <div className="sidebar-foot">
          <Link
            href={settingsNav.href}
            className="nav-link"
            aria-current={settingsNav.match(pathname) ? "page" : undefined}
          >
            <settingsNav.icon aria-hidden="true" />
            <span>{settingsNav.label}</span>
          </Link>
          <button
            type="button"
            className="nav-link sidebar-action-btn"
            onClick={toggleTheme}
            aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
          >
            {isDark ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
            <span>{isDark ? "Light mode" : "Dark mode"}</span>
          </button>
          {showDemo ? <DemoStatus /> : null}
          {user ? (
            <div className="sidebar-account">
              <Link href="/settings" className="sidebar-account-link" title={user.email}>
                <span className="account-avatar" aria-hidden="true">
                  {initials}
                </span>
                <span className="sidebar-account-copy">
                  <span className="sidebar-account-name-row">
                    <span className="sidebar-account-name">{displayName}</span>
                    {isAdmin ? (
                      <span className="role-pill role-pill-admin">Admin</span>
                    ) : showProBadge ? (
                      <span className="plan-pill plan-pill-pro">Pro</span>
                    ) : null}
                  </span>
                  <span className="sidebar-account-email">{user.email}</span>
                </span>
              </Link>
              <Tooltip>
                <TooltipTrigger
                  type="button"
                  className="icon-button sidebar-logout-btn"
                  onClick={() => void logout()}
                  aria-label="Sign out"
                >
                  <LogOut aria-hidden="true" width={14} height={14} />
                </TooltipTrigger>
                <TooltipContent>Sign out</TooltipContent>
              </Tooltip>
            </div>
          ) : null}
        </div>
      </aside>

      <aside className="rail rail-sidebar" aria-label="Primary">
        <Link href="/research" aria-label="Axiom workspace" className="rail-brand">
          <Mark className="brand-mark" />
        </Link>

        <Tooltip>
          <TooltipTrigger
            type="button"
            className="rail-new-btn"
            onClick={startNewResearch}
            aria-label="New Research"
          >
            <Plus aria-hidden="true" />
          </TooltipTrigger>
          <TooltipContent>New Research</TooltipContent>
        </Tooltip>

        <nav className="nav-list" aria-label="Workspace">
          {visiblePrimaryNav.map((item) => {
            const count = navBadgeCount(item.badgeKey);
            const badgeText = formatBadgeCount(count);
            const reviewBadge = Boolean(badgeText && item.badgeKey === "pendingReviews");
            const href = reviewBadge ? reviewNavHref : item.href;
            return (
              <Tooltip key={item.href}>
                <TooltipTrigger
                  className="nav-link"
                  render={
                    <Link
                      href={href}
                      aria-current={item.match(pathname) ? "page" : undefined}
                      aria-label={
                        badgeText
                          ? `${item.label}, ${count} ${count === 1 ? "run" : "runs"} awaiting review`
                          : item.label
                      }
                    />
                  }
                >
                  <item.icon aria-hidden="true" />
                  {badgeText ? (
                    <span className="rail-badge" aria-hidden="true">
                      {badgeText}
                    </span>
                  ) : null}
                </TooltipTrigger>
                <TooltipContent>
                  {badgeText
                    ? `${item.label} · ${count} awaiting review`
                    : item.label}
                </TooltipContent>
              </Tooltip>
            );
          })}
        </nav>

        <div className="sidebar-foot rail-foot">
          <Tooltip>
            <TooltipTrigger
              className="nav-link"
              render={
                <Link
                  href={settingsNav.href}
                  aria-label={settingsNav.label}
                  aria-current={settingsNav.match(pathname) ? "page" : undefined}
                />
              }
            >
              <settingsNav.icon aria-hidden="true" />
            </TooltipTrigger>
            <TooltipContent>{settingsNav.label}</TooltipContent>
          </Tooltip>

          <Tooltip>
            <TooltipTrigger
              type="button"
              className="nav-link sidebar-action-btn"
              onClick={toggleTheme}
              aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
            >
              {isDark ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
            </TooltipTrigger>
            <TooltipContent>{isDark ? "Switch to light mode" : "Switch to dark mode"}</TooltipContent>
          </Tooltip>

          <Tooltip>
            <TooltipTrigger
              type="button"
              className="nav-link sidebar-action-btn rail-expand-btn"
              onClick={toggleSidebar}
              aria-label="Expand sidebar"
            >
              <PanelLeftOpen aria-hidden="true" />
            </TooltipTrigger>
            <TooltipContent>Expand sidebar</TooltipContent>
          </Tooltip>

          {user ? (
            <Tooltip>
              <TooltipTrigger
                type="button"
                className="nav-link sidebar-action-btn"
                onClick={() => void logout()}
                aria-label="Sign out"
              >
                <LogOut aria-hidden="true" />
              </TooltipTrigger>
              <TooltipContent>
                Sign out ({displayName})
              </TooltipContent>
            </Tooltip>
          ) : null}

          {showDemo ? (
            <Tooltip>
              <TooltipTrigger className="icon-button" aria-label="Demo mode, simulated providers">
                <span className="demo-dot" />
              </TooltipTrigger>
              <TooltipContent>Demo mode — simulated providers</TooltipContent>
            </Tooltip>
          ) : null}
        </div>
      </aside>
    </>
  );
}

function DemoStatus() {
  return (
    <Tooltip>
      <TooltipTrigger className="demo-chip" aria-label="Demo mode, simulated providers">
        <span className="demo-dot" aria-hidden="true" />
        <span className="demo-chip-copy">
          <span className="demo-chip-title">Demo mode</span>
          <span className="demo-chip-sub">Simulated providers</span>
        </span>
      </TooltipTrigger>
      <TooltipContent>Demo mode — simulated providers</TooltipContent>
    </Tooltip>
  );
}
