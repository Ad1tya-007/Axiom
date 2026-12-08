"use client";

import { PageHeader } from "@/components/ui/PageHeader";
import { PromptComposer } from "@/features/research/PromptComposer";
import { RunTable } from "@/features/research/RunTable";
import { SampleStrip } from "@/features/research/SampleStrip";
import { useWorkspace } from "@/lib/workspace";

export function ResearchHome() {
  const { runs, getReport, loadError } = useWorkspace();
  const recent = runs.slice(0, 6);
  const reports = recent.map((run) => getReport(run.id)).filter((report) => report != null);

  return (
    <div className="page">
      <div className="page-narrow stack-lg">
        <PageHeader
          title="Research"
          subtitle="Ask a question, then follow the plan, the evidence, and the places a run had to recover."
        />
        <PromptComposer />
        {loadError ? <p className="banner banner-error" role="alert">{loadError}</p> : null}
        <div className="home-grid">
          <section aria-labelledby="recent-heading">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
              <h2 id="recent-heading" className="section-heading">Recent runs</h2>
            </div>
            <RunTable runs={recent} />
          </section>
          <SampleStrip runs={recent} reports={reports} />
        </div>
      </div>
    </div>
  );
}
