"use client";

import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Download, RotateCcw } from "lucide-react";
import { CollectedEvidence } from "@/features/graph/CollectedEvidence";
import type { CollectedDossier } from "@/lib/types";

export function FailedRunPanel({
  errorSummary,
  collected,
  onResume,
  onDownload,
}: {
  errorSummary?: string;
  collected?: CollectedDossier;
  onResume: () => Promise<void> | void;
  onDownload: (format: "md" | "json") => Promise<void> | void;
}) {
  const [resuming, setResuming] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const hasData = Boolean(
    collected &&
      (collected.findings.length > 0 ||
        collected.sources.length > 0 ||
        collected.evidence.length > 0 ||
        collected.critic !== null),
  );

  const preservedSummary = hasData && collected
    ? `${collected.findings.length} findings · ${collected.sources.length} sources · ${collected.evidence.length} passages preserved.`
    : "No research findings were stored before the failure.";

  async function handleResume() {
    if (resuming) return;
    setResuming(true);
    try {
      await onResume();
    } finally {
      setResuming(false);
    }
  }

  async function handleDownload(format: "md" | "json") {
    if (downloading) return;
    setDownloading(true);
    try {
      await onDownload(format);
    } finally {
      setDownloading(false);
    }
  }

  return (
    <section className="banner banner-error approval-banner" role="alert" aria-label="Run failed">
      <div className="approval-head">
        <div className="approval-copy">
          <p className="meta-label">Run failed</p>
          <strong>{errorSummary || "The run stopped before completion."}</strong>
          <p className="dossier-clamp">{preservedSummary}</p>
        </div>
        <div className="run-actions">
          <Button
            className="btn btn-primary"
            type="button"
            disabled={resuming}
            onClick={() => void handleResume()}
          >
            <RotateCcw aria-hidden="true" width={14} height={14} />
            {resuming ? "Resuming..." : "Resume run"}
          </Button>
          <Button
            className="btn"
            type="button"
            disabled={downloading}
            onClick={() => void handleDownload("md")}
          >
            <Download aria-hidden="true" width={14} height={14} />
            {downloading ? "Saving..." : "Save collected data"}
          </Button>
        </div>
      </div>
      {hasData && collected ? <CollectedEvidence collected={collected} outline={[]} /> : null}
    </section>
  );
}
