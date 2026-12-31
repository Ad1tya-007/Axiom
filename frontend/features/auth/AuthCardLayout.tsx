"use client";

import type { ReactNode } from "react";
import { PublicShell } from "@/components/shell/PublicShell";

export function AuthCardLayout({
  eyebrow,
  title,
  subtitle,
  children,
  footer,
}: {
  eyebrow: string;
  title: string;
  subtitle: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <PublicShell>
      <main className="auth-main">
        <section className="panel auth-card">
          <header className="auth-card-head">
            <p className="meta-label">{eyebrow}</p>
            <h1 className="auth-title">{title}</h1>
            <p className="auth-subtitle">{subtitle}</p>
          </header>
          {children}
          {footer ? <div className="auth-card-footer">{footer}</div> : null}
        </section>
      </main>
    </PublicShell>
  );
}
