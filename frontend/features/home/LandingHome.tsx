"use client";

import Link from "next/link";
import {
  ArrowRight,
  CheckCircle2,
  FileSearch,
  GitBranch,
  Lock,
  SlidersHorizontal,
  Workflow,
} from "lucide-react";
import { Mark } from "@/components/shell/Mark";
import { PublicShell } from "@/components/shell/PublicShell";
import { PricingCatalogSection } from "@/features/billing/PricingCatalogSection";
import { useAuth } from "@/lib/auth";

const pipelineStages = [
  {
    step: "01",
    name: "Plan",
    detail: "Break the question into research tasks",
    status: "completed" as const,
  },
  {
    step: "02",
    name: "Approve plan",
    detail: "Edit tasks & domain guardrails",
    status: "completed" as const,
  },
  {
    step: "03",
    name: "Research",
    detail: "Parallel tool calls with replay",
    status: "completed" as const,
  },
  {
    step: "04",
    name: "Evidence gate",
    detail: "Critic check & source pruning",
    status: "awaiting_review" as const,
  },
  {
    step: "05",
    name: "Synthesize",
    detail: "Cited report you can download",
    status: "queued" as const,
  },
];

const pillars = [
  {
    id: "workflow",
    eyebrow: "01 · Durable execution",
    icon: Workflow,
    title: "Checkpointed research graphs that recover cleanly",
    body: "Every research question becomes a saved plan of tasks. If a worker crashes, hits a rate limit, or loses the network, the run resumes from the last finished task instead of throwing away collected evidence.",
    specs: [
      "Idempotent tool gateway with cached replay",
      "Per-task retry budgets & live SSE telemetry",
      "Pause, resume, or cancel runs mid-flight",
    ],
  },
  {
    id: "gates",
    eyebrow: "02 · Human approval gates",
    icon: SlidersHorizontal,
    title: "Steer the plan and curate evidence before synthesis",
    body: "Axiom stops at two explicit control points so you never wait on an unexamined report. Review and edit the proposed task plan with domain allow/blocklists, then exclude weak passages or request targeted revisions before the report is written.",
    specs: [
      "Editable task plan and domain guardrails",
      "Snapshot-hashed pre-synthesis evidence selection",
      "Targeted task re-runs with critic feedback",
    ],
  },
  {
    id: "traceability",
    eyebrow: "03 · Sources and review",
    icon: FileSearch,
    title: "Trace every claim back to its source and tool call",
    body: "See where every claim came from: quoted sources, critic checks, and your approval notes. Download a Markdown report, plus a detailed run log if you need it.",
    specs: [
      "Inline citations linked to verified source excerpts",
      "Complete tool-call latency, cache, and policy audit",
      "One-click Markdown report downloads",
    ],
  },
];

export function LandingHome() {
  const { status, user } = useAuth();
  const signedIn = status === "authenticated" && Boolean(user);

  return (
    <PublicShell
      sectionLinks={[
        { href: "#workflow", label: "Workflow" },
        { href: "#gates", label: "Approval gates" },
        { href: "#traceability", label: "Traceability" },
        { href: "#pricing", label: "Pricing" },
      ]}
    >
      <main>
        <section className="landing-hero-section">
          <div className="landing-container landing-hero-grid">
            <div className="landing-hero-copy">
              <p className="landing-eyebrow">Durable multi-agent research engine</p>
              <h1 className="landing-hero-title">Research that survives failure.</h1>
              <p className="landing-hero-lead">
                Axiom plans complex questions, gathers grounded sources, checks claims, pauses for
                your approval, and writes reports that show where each citation came from.
              </p>

              <div className="landing-cta-row">
                {signedIn ? (
                  <>
                    <Link href="/research" className="btn btn-primary landing-cta-btn">
                      Enter workspace
                      <ArrowRight aria-hidden="true" width={15} height={15} />
                    </Link>
                    <Link href="/runs" className="btn landing-cta-btn">
                      Browse runs
                    </Link>
                  </>
                ) : (
                  <>
                    <Link href="/signup" className="btn btn-primary landing-cta-btn">
                      Start researching
                      <ArrowRight aria-hidden="true" width={15} height={15} />
                    </Link>
                    <Link href="/login" className="btn landing-cta-btn">
                      Sign in
                    </Link>
                  </>
                )}
              </div>

              <ul className="landing-trust-strip" aria-label="Architecture highlights">
                <li>
                  <GitBranch aria-hidden="true" width={14} height={14} />
                  <span>Runs that resume after a failure</span>
                </li>
                <li>
                  <CheckCircle2 aria-hidden="true" width={14} height={14} />
                  <span>Two-stage approval gates</span>
                </li>
                <li>
                  <Lock aria-hidden="true" width={14} height={14} />
                  <span>Private account-scoped runs</span>
                </li>
              </ul>
            </div>

            <aside className="panel landing-preview" aria-label="Axiom pipeline preview">
              <div className="landing-preview-head">
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className="demo-dot" aria-hidden="true" />
                  <span className="meta" style={{ color: "var(--text-primary)" }}>
                    run · wal-crash-recovery
                  </span>
                </div>
                <span className="badge" data-status="awaiting_review">
                  Awaiting evidence approval
                </span>
              </div>

              <p className="landing-preview-question">
                “How does PostgreSQL replay write-ahead log records after an unclean shutdown, and
                what prevents torn pages?”
              </p>

              <ol className="landing-pipeline-list">
                {pipelineStages.map((stage) => (
                  <li key={stage.step} className="landing-pipeline-item">
                    <span className="landing-pipeline-step">{stage.step}</span>
                    <div className="landing-pipeline-copy">
                      <span className="landing-pipeline-name">{stage.name}</span>
                      <span className="meta">{stage.detail}</span>
                    </div>
                    <span className="landing-stage-dot" data-status={stage.status} aria-hidden="true" />
                  </li>
                ))}
              </ol>

              <div className="landing-preview-foot">
                <div className="landing-preview-guardrails">
                  <span className="report-pill">allow: postgresql.org</span>
                  <span className="report-pill">4 verified passages</span>
                  <span className="report-pill">0 unsupported claims</span>
                </div>
                <div className="landing-trace-snippet">
                  <span className="meta-label">Citation lineage</span>
                  <p className="meta" style={{ margin: "4px 0 0", color: "var(--text-secondary)" }}>
                    [1] Full-page writes guard partial 8KB blocks → fetch_page · 184ms · critic:
                    supported
                  </p>
                </div>
              </div>
            </aside>
          </div>
        </section>

        <section className="landing-pillars-section" aria-label="Core capabilities">
          <div className="landing-container">
            <header className="landing-section-head">
              <p className="meta-label">Architecture</p>
              <h2 className="landing-section-title">
                Built for long-horizon investigations you can actually inspect.
              </h2>
            </header>

            <div className="landing-pillars-grid">
              {pillars.map((pillar) => (
                <article key={pillar.id} id={pillar.id} className="panel landing-pillar-card">
                  <div className="landing-pillar-top">
                    <span className="meta-label">{pillar.eyebrow}</span>
                    <span className="landing-pillar-icon" aria-hidden="true">
                      <pillar.icon width={16} height={16} />
                    </span>
                  </div>
                  <h3 className="landing-pillar-title">{pillar.title}</h3>
                  <p className="body-copy" style={{ margin: 0 }}>
                    {pillar.body}
                  </p>
                  <ul className="landing-pillar-specs">
                    {pillar.specs.map((spec) => (
                      <li key={spec} className="meta">
                        {spec}
                      </li>
                    ))}
                  </ul>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section id="pricing" className="landing-pillars-section" aria-label="Pricing">
          <div className="landing-container">
            <PricingCatalogSection compact />
          </div>
        </section>

        <section className="landing-closing-section">
          <div className="landing-container">
            <div className="panel landing-closing-card">
              <div>
                <p className="meta-label">Ready to investigate</p>
                <h2 className="landing-section-title" style={{ marginTop: 6 }}>
                  {signedIn
                    ? "Your research workspace is ready."
                    : "Start a durable research run in minutes."}
                </h2>
                <p className="body-copy" style={{ marginTop: 8, maxWidth: "56ch" }}>
                  {signedIn
                    ? "Launch a new multi-agent investigation, inspect active execution graphs, or download verified Markdown reports and traces."
                    : "Create a free account to run private investigations, steer research plans, and inspect every citation and tool call."}
                </p>
              </div>
              <div className="landing-cta-row">
                {signedIn ? (
                  <Link href="/research" className="btn btn-primary landing-cta-btn">
                    Open workspace
                    <ArrowRight aria-hidden="true" width={15} height={15} />
                  </Link>
                ) : (
                  <>
                    <Link href="/signup" className="btn btn-primary landing-cta-btn">
                      Create account
                      <ArrowRight aria-hidden="true" width={15} height={15} />
                    </Link>
                    <Link href="/login" className="btn landing-cta-btn">
                      Sign in
                    </Link>
                  </>
                )}
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="landing-footer">
        <div className="landing-container landing-footer-inner">
          <div className="landing-footer-brand">
            <Mark className="brand-mark" />
            <span className="brand-name">axiom</span>
          </div>
          <p className="meta">
            Research you can pause, review, and trace back to the sources.
          </p>
        </div>
      </footer>
    </PublicShell>
  );
}
