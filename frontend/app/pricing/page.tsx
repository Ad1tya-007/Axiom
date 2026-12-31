"use client";

import Link from "next/link";
import { usePreference } from "@ui-sdk/react/preferences";
import { ArrowRight, Moon, ShieldCheck, Sun } from "lucide-react";
import { Mark } from "@/components/shell/Mark";
import { PricingCatalogSection } from "@/features/billing/PricingCatalogSection";
import { useAuth } from "@/lib/auth";
import { themePreference } from "@/lib/preferences";

export default function PricingPage() {
  const { status, user, isAdmin } = useAuth();
  const { value: theme } = usePreference(themePreference);
  const isDark = theme === "dark";
  const signedIn = status === "authenticated" && Boolean(user);

  return (
    <div className="landing-page">
      <header className="landing-nav-wrap">
        <div className="landing-container landing-nav">
          <Link href="/" className="brand">
            <Mark className="brand-mark" />
            <span className="brand-copy">
              <span className="brand-name">axiom</span>
            </span>
          </Link>

          <nav className="landing-nav-links" aria-label="Overview">
            <Link href="/#workflow">Workflow</Link>
            <Link href="/#gates">Approval gates</Link>
            <Link href="/pricing" aria-current="page">
              Pricing
            </Link>
          </nav>
          <details className="landing-nav-menu">
            <summary className="btn btn-sm">Menu</summary>
            <nav className="landing-nav-menu-panel" aria-label="Overview">
              <Link href="/#workflow">Workflow</Link>
              <Link href="/#gates">Approval gates</Link>
              <Link href="/pricing" aria-current="page">
                Pricing
              </Link>
            </nav>
          </details>

          <div className="landing-nav-actions">
            <button
              type="button"
              className="icon-button"
              onClick={() => themePreference.set(isDark ? "light" : "dark")}
              aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
            >
              {isDark ? (
                <Sun aria-hidden="true" width={16} height={16} />
              ) : (
                <Moon aria-hidden="true" width={16} height={16} />
              )}
            </button>

            {signedIn ? (
              <>
                {isAdmin ? (
                  <span className="role-pill role-pill-admin">
                    <ShieldCheck aria-hidden="true" width={11} height={11} />
                    Admin
                  </span>
                ) : null}
                <Link href="/settings" className="btn btn-sm landing-billing-link">
                  Billing settings
                </Link>
                <Link href="/research" className="btn btn-primary btn-sm">
                  Open workspace
                  <ArrowRight aria-hidden="true" width={14} height={14} />
                </Link>
              </>
            ) : (
              <>
                <Link href="/login" className="btn btn-sm">
                  Sign in
                </Link>
                <Link href="/signup" className="btn btn-primary btn-sm">
                  Get started
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="landing-pillars-section">
        <div className="landing-container">
          <PricingCatalogSection />
        </div>
      </main>
    </div>
  );
}
