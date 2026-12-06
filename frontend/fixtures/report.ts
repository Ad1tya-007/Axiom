import type { Report } from "@/lib/types";
import { pick } from "@/fixtures/sources";

export const fixtureReports: Record<string, Report> = {
  run_9c4e1a: {
    runId: "run_9c4e1a",
    title:
      "How have research-evaluation suites measured citation faithfulness since 2023, and where do the published metrics disagree?",
    summary:
      "Since 2023 the field has used at least three different questions under the heading of citation faithfulness: whether an atomic claim is supported by a knowledge source, whether a visible citation entails the sentence it is attached to, and whether a long response stays inside a document it was given. Those scores are not interchangeable. Suites that publish one blended number hide the disagreement a research tool has to design for.",
    generatedAt: "2026-12-05T13:48:00.000Z",
    citationCoverage: { cited: 14, claims: 16 },
    outline: [
      { id: "findings", label: "Key findings" },
      { id: "metrics", label: "What the metrics count" },
      { id: "disagree", label: "Where suites disagree" },
      { id: "conflict", label: "Conflicting sources" },
      { id: "limits", label: "Limitations" },
      { id: "method", label: "Methodology" },
    ],
    sources: pick("factscore", "alce", "facts", "attribution", "simpleqa", "longfact"),
    limitations: [
      "This sample report only covers suites named in the fixture sources. It is not a census of every 2024–2026 paper.",
      "Judge-model agreement is not re-estimated here. Where a paper reports a human correlation, that number is the paper’s, not a new measurement.",
    ],
    blocks: [
      {
        type: "callout",
        tone: "findings",
        title: "Key findings",
        body: "Precision-style factuality, visible citation precision, and document grounding answer different questions. A model can score well on one and poorly on another without either number being wrong. Research tools should store the metric name next to the score and refuse to average them.",
      },
      { type: "heading", id: "metrics", text: "What the metrics count" },
      {
        type: "paragraph",
        text: "FActScore decomposes a generation into atomic facts and estimates the fraction supported by a knowledge source {{factscore}}. That is a precision-style factuality score. It does not require the model to show a citation, and it does not penalize a true claim that the chosen knowledge source happens to omit.",
      },
      {
        type: "paragraph",
        text: "ALCE keeps two citation numbers apart: citation recall, for whether the statement’s content is covered by the citations the model emitted, and citation precision, for whether those citations entail the statement {{alce}}. Collapsing the pair into a single “citation score” drops the failure mode where a model cites a real document that does not support the sentence.",
      },
      {
        type: "paragraph",
        text: "FACTS Grounding asks whether a long response stays inside a document the system was given {{facts}}. A grounded response can still fail a citation check if it never points at the supporting span. Grounding is evidence of restraint against the context, not evidence that a reader can audit the claim.",
      },
      {
        type: "table",
        caption: "Three questions that share a name and not a denominator.",
        columns: ["Suite", "Unit", "What a miss means"],
        rows: [
          ["FActScore", "Atomic fact", "The knowledge source does not support the fact"],
          ["ALCE", "Citation on a sentence", "The citation is missing, or it does not entail the sentence"],
          ["FACTS Grounding", "Response vs. context", "The response uses material outside the provided document"],
        ],
      },
      { type: "heading", id: "disagree", text: "Where suites disagree" },
      {
        type: "paragraph",
        text: "A survey of automatic citation metrics argues that document-level citation and sentence-level support are different claims, and that leaderboards which blend them conceal the split {{attribution}}. The practical consequence is that “citation faithfulness” on a model card may mean any of the three rows above.",
      },
      {
        type: "list",
        items: [
          "Short-answer factuality sets such as SimpleQA grade an answer against a reference. They are not citation audits {{simpleqa}}.",
          "Search-verified long-form pipelines check whether a claim can be supported on the web. That support may never have been a citation the model produced {{longfact}}.",
          "A high grounding score can coexist with a low citation-precision score when the model paraphrases a document and cites nothing {{facts}} {{alce}}.",
        ],
      },
      { type: "heading", id: "conflict", text: "Conflicting sources" },
      {
        type: "callout",
        tone: "conflict",
        title: "One phrase, two denominators",
        body: "Vendor model cards in the wider sample often say “citation score” for a blended chart. The ALCE paper treats precision and recall as separate, and the survey note says blending them hides sentence-level failures {{alce}} {{attribution}}. The fixture does not resolve which chart a given 2026 card used. It only records that the word is not stable.",
      },
      { type: "heading", id: "limits", text: "Limitations" },
      {
        type: "callout",
        tone: "limitation",
        title: "What this sample does not settle",
        body: "Human agreement with each judge is taken from the papers that report it. This run did not re-annotate a shared item set, so it cannot say which metric is “more correct.” Coverage is the six sources listed, not the full literature since 2023.",
      },
      {
        type: "list",
        items: [
          "No shared item set was re-scored under all three definitions.",
          "SimpleQA is included only to mark a metric that should not be averaged in {{simpleqa}}.",
          "Two claims in the draft were left uncited and are omitted from the findings rather than given a placeholder citation.",
        ],
      },
      { type: "heading", id: "method", text: "Methodology" },
      {
        type: "callout",
        tone: "method",
        title: "How the sample run was bounded",
        body: "The supervisor planned three research tasks plus critique and synthesis. The critic accepted 16 evidence items and flagged one survey sentence that mixed document-level and sentence-level claims. Synthesis was allowed to cite only accepted items. This page is fixture copy for the interface, not a live web retrieval.",
      },
    ],
  },
  run_c0b3e6: {
    runId: "run_c0b3e6",
    title:
      "How large are typical revisions to national GDP flash estimates, and which statistical offices publish the full revision path?",
    summary:
      "Flash GDP estimates are provisional by design. The offices in this sample do not publish one universal revision size. They publish a path — later vintages, and in some cases a distribution — and the path is only comparable when the office actually releases it.",
    generatedAt: "2026-11-28T06:05:00.000Z",
    citationCoverage: { cited: 7, claims: 9 },
    outline: [
      { id: "findings", label: "Key findings" },
      { id: "offices", label: "What three offices publish" },
      { id: "limits", label: "Limitations" },
      { id: "method", label: "Methodology" },
    ],
    sources: pick("bea", "ons", "eurostat"),
    limitations: [
      "Three offices are not a world sample. Offices that do not deposit a vintage series are invisible here.",
      "No numerical “typical revision” is stated unless the cited office page states one. This fixture does not invent a percentage.",
    ],
    blocks: [
      {
        type: "callout",
        tone: "findings",
        title: "Key findings",
        body: "A single error bar for “GDP revisions” is not something these offices publish in common. The useful record is the vintage path: advance, later estimates, and an annual benchmark. Where that path is missing, the flash number should stay labeled provisional.",
      },
      { type: "heading", id: "offices", text: "What three offices publish" },
      {
        type: "paragraph",
        text: "The U.S. Bureau of Economic Analysis describes advance, second, and third estimates, followed by annual updates, and it retains the vintage series rather than overwriting the flash with a single corrected figure {{bea}}.",
      },
      {
        type: "paragraph",
        text: "The UK Office for National Statistics documents quarterly GDP revisions through the Blue Book and treats the size of revisions as a distribution over recent quarters, not one number that applies to every release {{ons}}.",
      },
      {
        type: "paragraph",
        text: "Eurostat’s flash estimates are explicitly provisional. Later vintages exist, but member-state coverage of that path is uneven, so a European average can hide offices that never publish one {{eurostat}}.",
      },
      {
        type: "table",
        caption: "Revision path, as described by each office in the sample. No cross-office percentage is computed.",
        columns: ["Office", "Flash labeled provisional", "Later path published"],
        rows: [
          ["BEA", "Yes", "Vintage estimates"],
          ["ONS", "Yes", "Blue Book distribution"],
          ["Eurostat", "Yes", "Uneven across members"],
        ],
      },
      { type: "heading", id: "limits", text: "Limitations" },
      {
        type: "callout",
        tone: "limitation",
        title: "Unanswered",
        body: "The sample does not estimate a typical absolute revision in percentage points. The office pages describe process and, for the UK, a distribution, but this run did not recompute that distribution from microdata.",
      },
      { type: "heading", id: "method", text: "Methodology" },
      {
        type: "callout",
        tone: "method",
        title: "Sample scope",
        body: "Survey depth, three research tasks, critic accepted seven items and flagged none. Synthesis quoted offices in their own words and left two comparative claims uncited, so those claims are not in the findings. Fixture report, not a live retrieval.",
      },
    ],
  },
};

export function reportFor(runId: string): Report | undefined {
  return fixtureReports[runId];
}
