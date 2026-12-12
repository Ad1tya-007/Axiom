"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import { usePreference } from "@ui-sdk/react/preferences";
import { Moon, PanelLeftClose, PanelLeftOpen, Plus, Sun } from "lucide-react";
import { Mark } from "@/components/shell/Mark";
import { primaryNav, settingsNav } from "@/components/shell/nav";
import { sidebarPreference, themePreference } from "@/lib/preferences";
import { useWorkspace } from "@/lib/workspace";

export function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const { health } = useWorkspace();
  const { value: theme } = usePreference(themePreference);
  const { value: sidebarMode } = usePreference(sidebarPreference);
  const showDemo = health?.demoMode !== false;

  const isDark = theme === "dark";
  const isCollapsed = sidebarMode === "collapsed";

  function toggleTheme() {
    themePreference.set(isDark ? "light" : "dark");
  }

  function toggleSidebar() {
    sidebarPreference.set(isCollapsed ? "expanded" : "collapsed");
  }

  function startNewResearch() {
    if (pathname === "/") {
      const input = document.getElementById("research-question");
      if (input instanceof HTMLTextAreaElement) {
        input.focus();
        input.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }
    router.push("/");
  }

  return (
    <>
      <aside className="sidebar desktop-sidebar" aria-label="Primary">
        <div className="sidebar-head">
          <Link href="/" className="brand">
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
          {primaryNav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="nav-link"
              aria-current={item.match(pathname) ? "page" : undefined}
            >
              <item.icon aria-hidden="true" />
              <span>{item.label}</span>
            </Link>
          ))}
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
        </div>
      </aside>

      <aside className="rail rail-sidebar" aria-label="Primary">
        <Link href="/" aria-label="Axiom home" className="rail-brand">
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
          {primaryNav.map((item) => (
            <Tooltip key={item.href}>
              <TooltipTrigger
                className="nav-link"
                render={
                  <Link
                    href={item.href}
                    aria-current={item.match(pathname) ? "page" : undefined}
                    aria-label={item.label}
                  />
                }
              >
                <item.icon aria-hidden="true" />
              </TooltipTrigger>
              <TooltipContent>{item.label}</TooltipContent>
            </Tooltip>
          ))}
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
