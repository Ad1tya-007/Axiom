"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { PromptComposer } from "@/features/research/PromptComposer";
import { RunTable } from "@/features/research/RunTable";
import { SampleStrip } from "@/features/research/SampleStrip";
import { useWorkspace } from "@/lib/workspace";

export function ResearchHome() {
  const { runs, getReport, loadError } = useWorkspace();
  const recent = runs.slice(0, 6);
  const reports = recent.map((run) => getReport(run.id)).filter((report) => report != null);

  return (
    <div className="page home-page">
      <div className="home-stage">
        <header className="home-hero">
          <h1 className="hero-title">What would you like to investigate?</h1>
          <p className="hero-sub">
            Ask a question, then follow the plan, the evidence, and the places a run had to recover.
          </p>
        </header>

        <PromptComposer />

        {loadError ? (
          <p className="banner banner-error home-error" role="alert">
            {loadError}
          </p>
        ) : null}
      </div>

      <div className="home-lower">
        <SampleStrip runs={recent} reports={reports} />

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
                No research runs yet. Ask a question above or pick a starter prompt to begin.
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
