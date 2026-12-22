"use client";

import Link from "next/link";
import { ArrowRight, Sparkles } from "lucide-react";
import { ApprovalInbox } from "@/features/research/ApprovalInbox";
import { PromptComposer } from "@/features/research/PromptComposer";
import { RunTable } from "@/features/research/RunTable";
import { SampleStrip } from "@/features/research/SampleStrip";
import { RESEARCH_TEMPLATES } from "@/lib/research-templates";
import { useWorkspace } from "@/lib/workspace";

export function ResearchHome() {
  const {
    runs,
    runsSummary,
    pendingReviewRuns,
    pendingReviewCount,
    getReport,
    loadError,
  } = useWorkspace();
  const recent = runs.slice(0, 6);
  const reports = recent.map((run) => getReport(run.id)).filter((report) => report != null);
  const showWelcome = runs.length === 0;

  return (
    <div className="page home-page">
      {pendingReviewRuns.length > 0 ? (
        <div className="home-inbox-wrap">
          <ApprovalInbox runs={pendingReviewRuns} totalCount={pendingReviewCount} />
        </div>
      ) : null}

      <div className="home-stage">
        <header className="home-hero">
          <h1 className="hero-title">What would you like to investigate?</h1>
          <p className="hero-sub">
            Ask a question, then follow the plan, the evidence, and the places a run had to recover.
          </p>
        </header>

        {showWelcome ? (
          <section className="welcome-templates" aria-labelledby="welcome-templates-heading">
            <div className="welcome-templates-copy">
              <h2 id="welcome-templates-heading" className="section-heading">
                Start from a research template
              </h2>
              <p className="body-copy">
                Each template sets depth, source mode, domain guardrails, and optional synthesis
                guidance so the first run already matches the kind of report you want.
              </p>
            </div>
            <div className="welcome-template-grid">
              {RESEARCH_TEMPLATES.map((template) => (
                <button
                  key={template.id}
                  type="button"
                  className="welcome-template-card"
                  onClick={() => {
                    window.dispatchEvent(
                      new CustomEvent("axiom-apply-research-template", {
                        detail: template.id,
                      }),
                    );
                    const input = document.getElementById("research-question");
                    if (input instanceof HTMLTextAreaElement) input.focus();
                  }}
                >
                  <span className="welcome-template-kicker">
                    <Sparkles aria-hidden="true" />
                    {template.shortLabel}
                  </span>
                  <strong>{template.title}</strong>
                  <span>{template.description}</span>
                </button>
              ))}
            </div>
          </section>
        ) : null}

        <PromptComposer showTemplates={!showWelcome} />

        {loadError ? (
          <p className="banner banner-error home-error" role="alert">
            {loadError}
          </p>
        ) : null}
      </div>

      <div className="home-lower">
        <SampleStrip runs={recent} reports={reports} summary={runsSummary} />

        <section aria-labelledby="recent-heading" className="home-recent">
          <div className="section-row">
            <h2 id="recent-heading" className="section-heading">
              Recent runs
            </h2>
            {runs.length > 0 ? (
              <Link href="/runs" className="inline-link">
                View all runs
                <ArrowRight aria-hidden="true" width={13} height={13} />
              </Link>
            ) : null}
          </div>
          {recent.length > 0 ? (
            <RunTable runs={recent} />
          ) : (
            <div className="panel empty-inline">
              <p className="body-copy" style={{ margin: 0 }}>
                No research runs yet. Choose a template above, ask a question, or pick a starter
                prompt to begin.
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
