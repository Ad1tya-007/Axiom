"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu } from "lucide-react";
import { Drawer, DrawerBackdrop, DrawerContent, DrawerTitle, DrawerTrigger } from "@ui-sdk/react/drawer";
import { useState } from "react";
import { CommandPalette } from "@/components/shell/CommandPalette";
import { Mark } from "@/components/shell/Mark";
import { primaryNav, settingsNav } from "@/components/shell/nav";
import { useWorkspace } from "@/lib/workspace";

export function TopBar() {
  const pathname = usePathname();
  const { getRun, notice, health } = useWorkspace();
  const showDemo = health?.demoMode !== false;
  const [navOpen, setNavOpen] = useState(false);
  const runMatch = pathname.match(/^\/runs\/([^/]+)/);
  const run = runMatch ? getRun(decodeURIComponent(runMatch[1])) : undefined;
  const crumbs = breadcrumb(pathname, run?.id);

  return (
    <header className="topbar">
      <Drawer open={navOpen} onOpenChange={setNavOpen} side="left">
        <DrawerTrigger className="icon-button mobile-only" aria-label="Open navigation">
          <Menu aria-hidden="true" />
        </DrawerTrigger>
        <DrawerBackdrop />
        <DrawerContent>
          <DrawerTitle className="sr-only">Navigation</DrawerTitle>
          <Link href="/" className="brand" onClick={() => setNavOpen(false)}>
            <Mark className="brand-mark" />
            <span>
              <span className="brand-name">axiom</span>
              <span className="brand-kicker">Research engine</span>
            </span>
          </Link>
          <nav className="nav-list" aria-label="Mobile">
            {[...primaryNav, settingsNav].map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className="nav-link"
                aria-current={item.match(pathname) ? "page" : undefined}
                onClick={() => setNavOpen(false)}
              >
                <item.icon aria-hidden="true" />
                {item.label}
              </Link>
            ))}
          </nav>
          {showDemo ? (
            <p className="demo-chip" style={{ marginTop: 16 }}>
              <span className="demo-dot" aria-hidden="true" />
              Demo mode — simulated providers
            </p>
          ) : null}
        </DrawerContent>
      </Drawer>
      <nav className="crumbs" aria-label="Breadcrumb">
        {crumbs.map((crumb, index) => (
          <span key={crumb.href} style={{ display: "inline-flex", alignItems: "center", gap: 6, minWidth: 0 }}>
            {index > 0 ? <span aria-hidden="true">/</span> : null}
            {index === crumbs.length - 1 ? (
              <span aria-current="page" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {crumb.label}
              </span>
            ) : (
              <Link href={crumb.href}>{crumb.label}</Link>
            )}
          </span>
        ))}
        {run ? <span className="crumb-id">{run.id}</span> : null}
      </nav>
      <div className="topbar-spacer" />
      {showDemo ? (
        <span className="sample-pill" title="DEMO MODE — simulated providers">
          <span className="demo-dot" aria-hidden="true" />
          Demo
        </span>
      ) : null}
      <CommandPalette />
      {notice ? <div className="notice-toast">{notice}</div> : null}
    </header>
  );
}

function breadcrumb(pathname: string, runId?: string) {
  if (pathname === "/") return [{ href: "/", label: "Research" }];
  if (pathname === "/runs") return [{ href: "/runs", label: "Runs" }];
  if (pathname.startsWith("/runs/") && pathname.endsWith("/report") && runId) {
    return [
      { href: "/runs", label: "Runs" },
      { href: `/runs/${runId}`, label: runId },
      { href: pathname, label: "Report" },
    ];
  }
  if (pathname.startsWith("/runs/") && runId) {
    return [
      { href: "/runs", label: "Runs" },
      { href: `/runs/${runId}`, label: "Execution" },
    ];
  }
  if (pathname.startsWith("/evaluations")) return [{ href: "/evaluations", label: "Evaluations" }];
  if (pathname.startsWith("/settings")) return [{ href: "/settings", label: "Settings" }];
  return [{ href: "/", label: "Axiom" }];
}
