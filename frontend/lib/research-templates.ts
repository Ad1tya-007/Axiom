import type { RunConfig } from "./types";

export type ResearchTemplateId =
  | "technical-architecture"
  | "academic-literature"
  | "competitive-landscape"
  | "risk-due-diligence";

export type ResearchTemplate = {
  id: ResearchTemplateId;
  title: string;
  shortLabel: string;
  description: string;
  depth: RunConfig["depth"];
  sources: RunConfig["sources"];
  budget: RunConfig["budget"];
  requirePlanApproval: boolean;
  allowedDomains: string[];
  blockedDomains: string[];
  synthesisGuidance: string;
  samplePrompt: string;
};

export const RESEARCH_TEMPLATES: readonly ResearchTemplate[] = [
  {
    id: "technical-architecture",
    title: "Technical Architecture Deep Dive",
    shortLabel: "Architecture",
    description:
      "System internals, official specifications, durability guarantees, and concrete failure-mode trade-offs.",
    depth: "deep",
    sources: "primary",
    budget: "extended",
    requirePlanApproval: true,
    allowedDomains: [],
    blockedDomains: ["medium.com", "reddit.com", "quora.com"],
    synthesisGuidance:
      "Emphasize system architecture, failure modes, durability guarantees, and engineering trade-offs grounded in official documentation or specifications.",
    samplePrompt: "How does Postgres replay a WAL record after a crash?",
  },
  {
    id: "academic-literature",
    title: "Academic Literature Review",
    shortLabel: "Literature",
    description:
      "Peer-reviewed papers and preprints with explicit coverage of methodology, benchmarks, and replication gaps.",
    depth: "deep",
    sources: "primary",
    budget: "extended",
    requirePlanApproval: true,
    allowedDomains: [
      "arxiv.org",
      "acm.org",
      "ieee.org",
      "nature.com",
      "semanticscholar.org",
    ],
    blockedDomains: ["reddit.com", "medium.com"],
    synthesisGuidance:
      "Prioritize peer-reviewed papers and preprints. Highlight methodology, benchmark datasets, replication gaps, and points of consensus versus open debate.",
    samplePrompt:
      "How have evaluation suites measured citation faithfulness since 2023?",
  },
  {
    id: "competitive-landscape",
    title: "Competitive Landscape",
    shortLabel: "Competitive",
    description:
      "Structured comparison of capabilities, deployment models, pricing, and verifiable differentiators.",
    depth: "standard",
    sources: "mixed",
    budget: "standard",
    requirePlanApproval: true,
    allowedDomains: [],
    blockedDomains: ["reddit.com", "quora.com", "pinterest.com"],
    synthesisGuidance:
      "Structure findings along consistent comparison axes: core capabilities, deployment model, pricing or operational overhead, and verifiable differentiators or limitations.",
    samplePrompt:
      "Compare durable workflow engines for multi-step AI agent orchestration.",
  },
  {
    id: "risk-due-diligence",
    title: "Risk & Due Diligence",
    shortLabel: "Due Diligence",
    description:
      "Operational, security, regulatory, and lock-in audit separating verified disclosures from uncorroborated claims.",
    depth: "deep",
    sources: "mixed",
    budget: "extended",
    requirePlanApproval: true,
    allowedDomains: [],
    blockedDomains: ["medium.com", "quora.com", "reddit.com"],
    synthesisGuidance:
      "Surface operational, security, compliance, and lock-in risks explicitly. Separate verified disclosures from uncorroborated claims and call out missing evidence.",
    samplePrompt:
      "Can single-node SQLite replace PostgreSQL for checkpointed agent runs?",
  },
] as const;

export function findResearchTemplate(
  id: string | null | undefined,
): ResearchTemplate | undefined {
  if (!id) return undefined;
  return RESEARCH_TEMPLATES.find((template) => template.id === id);
}
