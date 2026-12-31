"use client";

import { PublicShell } from "@/components/shell/PublicShell";
import { PricingCatalogSection } from "@/features/billing/PricingCatalogSection";

export default function PricingPage() {
  return (
    <PublicShell current="pricing">
      <main className="landing-pillars-section">
        <div className="landing-container">
          <PricingCatalogSection />
        </div>
      </main>
    </PublicShell>
  );
}
