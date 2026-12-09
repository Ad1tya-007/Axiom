"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Sidebar } from "@/components/shell/Sidebar";
import { TopBar } from "@/components/shell/TopBar";
import { cx } from "@/lib/cx";

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const runWorkspace = /^\/runs\/[^/]+\/?$/.test(pathname);

  return (
    <div className="shell">
      <a href="#content" className="sr-only">
        Skip to content
      </a>
      <Sidebar />
      <div className="main-column">
        <TopBar />
        <main id="content" className={cx(runWorkspace && "run-fill")} style={{ minHeight: 0, flex: 1, display: "flex", flexDirection: "column" }}>
          {children}
        </main>
      </div>
    </div>
  );
}
