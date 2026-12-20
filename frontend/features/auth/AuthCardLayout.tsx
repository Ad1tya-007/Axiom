"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { usePreference } from "@ui-sdk/react/preferences";
import { Moon, Sun } from "lucide-react";
import { Mark } from "@/components/shell/Mark";
import { themePreference } from "@/lib/preferences";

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
  const { value: theme } = usePreference(themePreference);
  const isDark = theme === "dark";

  return (
    <div className="auth-page">
      <header className="auth-topbar">
        <Link href="/" className="brand">
          <Mark className="brand-mark" />
          <span className="brand-copy">
            <span className="brand-name">axiom</span>
          </span>
        </Link>
        <button
          type="button"
          className="icon-button"
          onClick={() => themePreference.set(isDark ? "light" : "dark")}
          aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
        >
          {isDark ? <Sun aria-hidden="true" width={16} height={16} /> : <Moon aria-hidden="true" width={16} height={16} />}
        </button>
      </header>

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
    </div>
  );
}
