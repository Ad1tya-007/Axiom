"use client";

import Link from "next/link";
import type { ComposerPreview } from "@/lib/billing";

export function ComposerCostPreview({
  preview,
  compact = false,
}: {
  preview: ComposerPreview;
  compact?: boolean;
}) {
  const tone =
    preview.primaryAction.blocksSubmit || preview.lockedWarnings.length > 0
      ? "is-blocked"
      : preview.consumesCredit || preview.exhaustsIncludedQuota
        ? "is-warning"
        : "";

  if (compact) {
    return (
      <div
        className={`composer-cost-preview composer-cost-preview--compact${tone ? ` ${tone}` : ""}`}
        role="status"
        aria-live="polite"
      >
        <p className="composer-cost-preview-copy">{preview.shortCopy}</p>
        {preview.quotaNote ? (
          <p className="composer-cost-preview-note">{preview.quotaNote}</p>
        ) : null}
        {preview.billingEnforced ? (
          <Link href="/settings#billing" className="composer-cost-preview-link">
            Billing
          </Link>
        ) : null}
      </div>
    );
  }

  return (
    <div
      className={`composer-cost-preview${tone ? ` ${tone}` : ""}`}
      role="status"
      aria-live="polite"
    >
      <div className="composer-cost-preview-chips">
        <span className="composer-cost-chip">{preview.remainingRunsLabel}</span>
        <span className="composer-cost-chip">{preview.creditBalanceLabel}</span>
        <span className="composer-cost-chip">{preview.toolCallCapLabel}</span>
        {preview.seedLabel ? (
          <span className="composer-cost-chip">{preview.seedLabel}</span>
        ) : null}
        <span className={`composer-cost-chip composer-cost-chip--${preview.costBand}`}>
          {preview.costLatencyLabel}
        </span>
      </div>
      {preview.lockedWarnings.length > 0 ? (
        <ul className="composer-cost-preview-warnings">
          {preview.lockedWarnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}
      {preview.quotaNote && preview.lockedWarnings.length === 0 ? (
        <p className="composer-cost-preview-note">{preview.quotaNote}</p>
      ) : null}
      {preview.billingEnforced ? (
        <Link href="/settings#billing" className="composer-cost-preview-link">
          View billing
        </Link>
      ) : null}
    </div>
  );
}
