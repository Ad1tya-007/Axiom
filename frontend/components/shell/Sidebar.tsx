"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import { Mark } from "@/components/shell/Mark";
import { primaryNav, settingsNav } from "@/components/shell/nav";
import { useWorkspace } from "@/lib/workspace";

export function Sidebar() {
  const pathname = usePathname();
  const { health } = useWorkspace();
  const showDemo = health?.demoMode !== false;

  return (
    <>
      <aside className="sidebar desktop-sidebar" aria-label="Primary">
        <Link href="/" className="brand">
          <Mark className="brand-mark" />
          <span>
            <span className="brand-name">axiom</span>
            <span className="brand-kicker">Research engine</span>
          </span>
        </Link>
        <nav className="nav-list" aria-label="Workspace">
          {primaryNav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="nav-link"
              aria-current={item.match(pathname) ? "page" : undefined}
            >
              <item.icon aria-hidden="true" />
              {item.label}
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
            {settingsNav.label}
          </Link>
          {showDemo ? <DemoStatus /> : null}
        </div>
      </aside>
      <aside className="rail rail-sidebar" aria-label="Primary">
        <Link href="/" aria-label="Axiom home" className="brand" style={{ padding: "4px 0 12px" }}>
          <Mark className="brand-mark" />
        </Link>
        <nav className="nav-list" aria-label="Workspace">
          {primaryNav.map((item) => (
            <Tooltip key={item.href}>
              <TooltipTrigger
                className="nav-link"
                render={<Link href={item.href} aria-current={item.match(pathname) ? "page" : undefined} aria-label={item.label} />}
              >
                <item.icon aria-hidden="true" />
              </TooltipTrigger>
              <TooltipContent>{item.label}</TooltipContent>
            </Tooltip>
          ))}
        </nav>
        <div className="sidebar-foot" style={{ alignItems: "center" }}>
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
          {showDemo ? (
            <Tooltip>
              <TooltipTrigger className="icon-button" aria-label="Demo mode, simulated providers">
                <span className="demo-dot" />
              </TooltipTrigger>
              <TooltipContent>DEMO MODE — simulated providers</TooltipContent>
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
        <span>
          <span className="meta-label" style={{ display: "block" }}>Demo mode</span>
          Simulated providers
        </span>
      </TooltipTrigger>
      <TooltipContent>DEMO MODE — simulated providers</TooltipContent>
    </Tooltip>
  );
}
