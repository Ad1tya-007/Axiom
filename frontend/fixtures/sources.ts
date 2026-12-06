import type { Source } from "@/lib/types";

export const sources = {
  factscore: {
    id: "factscore",
    title: "FActScore: Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation",
    domain: "aclanthology.org",
    url: "https://aclanthology.org/2023.emnlp-main.741/",
    publisher: "EMNLP",
    retrievedAt: "2026-12-05T13:42:12.000Z",
    excerpt:
      "FActScore breaks a generation into atomic facts and estimates the fraction supported by a given knowledge source. It is a precision-style measure, not a recall of every claim a reader might expect.",
  },
  alce: {
    id: "alce",
    title: "Enabling Large Language Models to Generate Text with Citations",
    domain: "aclanthology.org",
    url: "https://aclanthology.org/2023.emnlp-main.398/",
    publisher: "EMNLP",
    retrievedAt: "2026-12-05T13:42:40.000Z",
    excerpt:
      "ALCE reports citation recall and citation precision separately: whether cited passages entail the statement, and whether the statement’s content is covered by the citations that were emitted.",
  },
  facts: {
    id: "facts",
    title: "FACTS Grounding: A Benchmark for Evaluating LLM Factuality in Long-form Grounded Responses",
    domain: "arxiv.org",
    url: "https://arxiv.org/abs/2501.03200",
    publisher: "arXiv",
    retrievedAt: "2026-12-05T13:43:05.000Z",
    excerpt:
      "The benchmark judges whether a response is grounded in the provided document context. A high grounding score does not, by itself, mean the response cited the supporting span.",
  },
  attribution: {
    id: "attribution",
    title:
      "Attribution, Hallucination, and the Difference Between Citing a Document and Supporting a Sentence: A Survey of Automatic Citation Metrics for Long-Form Generation",
    domain: "transactions.aclweb.org",
    url: "https://example.org/axiom-fixture/citation-survey",
    publisher: "Sample literature note",
    retrievedAt: "2026-12-05T13:44:18.000Z",
    excerpt:
      "Document-level citation and sentence-level support answer different questions. Suites that collapse them into one leaderboard number hide disagreements that matter for research tools.",
  },
  simpleqa: {
    id: "simpleqa",
    title: "SimpleQA: Measuring short-form factuality in large language models",
    domain: "openai.com",
    url: "https://openai.com/index/introducing-simpleqa/",
    publisher: "OpenAI",
    retrievedAt: "2026-12-05T13:44:51.000Z",
    excerpt:
      "SimpleQA grades short answers against a reference. It is a factuality check, not a citation-faithfulness check, and should not be averaged with passage-level citation scores.",
  },
  longfact: {
    id: "longfact",
    title: "Long-form factuality in large language models",
    domain: "arxiv.org",
    url: "https://arxiv.org/abs/2403.18802",
    publisher: "arXiv",
    retrievedAt: "2026-12-05T13:45:10.000Z",
    excerpt:
      "SAFE and related long-form factuality pipelines search the web to verify atomic claims. Search-verified support is not the same as a citation the model itself produced.",
  },
  modelcard: {
    id: "modelcard",
    title: "Model card: passage-citation results are reported against an internal slice, not a public suite",
    domain: "huggingface.co",
    url: "https://example.org/axiom-fixture/model-card",
    publisher: "Sample model card",
    retrievedAt: "2026-12-06T10:22:00.000Z",
    excerpt:
      "The card claims parity with a proprietary system on “citation tasks” and links a blog chart. The underlying item set is not released.",
  },
  independent: {
    id: "independent",
    title: "Independent re-run of two 2026 open-weight citation claims",
    domain: "example.org",
    url: "https://example.org/axiom-fixture/rerun",
    publisher: "Sample lab note",
    retrievedAt: "2026-12-06T10:24:00.000Z",
    excerpt:
      "On a 40-item public slice, one open-weight model matched the proprietary baseline within noise. The second fell short once answers had to quote a span, not just name a paper.",
  },
  pg16: {
    id: "pg16",
    title: "PostgreSQL 16 release notes — WAL and recovery",
    domain: "postgresql.org",
    url: "https://www.postgresql.org/docs/release/16.0/",
    publisher: "PostgreSQL Global Development Group",
    retrievedAt: "2026-12-06T04:40:00.000Z",
    excerpt:
      "Version 16 notes incremental changes to recovery and monitoring. They do not describe a new crash-consistency model.",
  },
  pg18: {
    id: "pg18",
    title: "PostgreSQL 18 release notes — server, WAL, and monitoring",
    domain: "postgresql.org",
    url: "https://www.postgresql.org/docs/release/18.0/",
    publisher: "PostgreSQL Global Development Group",
    retrievedAt: "2026-12-06T04:48:00.000Z",
    excerpt:
      "The notes list specific WAL and monitoring changes. Marketing summaries that call this a rewrite of crash recovery are not supported by the notes themselves.",
  },
  vendorblog: {
    id: "vendorblog",
    title: "Why Postgres 18 makes crash recovery effectively instant",
    domain: "vendor.example",
    url: "https://example.org/axiom-fixture/vendor-blog",
    publisher: "Sample vendor blog",
    retrievedAt: "2026-12-06T05:02:00.000Z",
    excerpt:
      "The post claims recovery time no longer depends on WAL volume. The linked release notes do not state that bound.",
  },
  sqlite: {
    id: "sqlite",
    title: "SQLite locking and write concurrency",
    domain: "sqlite.org",
    url: "https://www.sqlite.org/lockingv3.html",
    publisher: "SQLite",
    retrievedAt: "2026-12-05T16:10:00.000Z",
    excerpt:
      "A single writer is the normal case. WAL mode allows concurrent readers with one writer, which is a different regime from dozens of concurrent checkpoint writers.",
  },
  crossref: {
    id: "crossref",
    title: "Crossref retraction and update metadata",
    domain: "crossref.org",
    url: "https://www.crossref.org/documentation/retrieve-metadata/retraction-watch/",
    publisher: "Crossref",
    retrievedAt: "2026-12-04T08:12:00.000Z",
    excerpt:
      "Retraction relationships depend on publishers depositing update metadata. Absence from the public record is not proof a notice was never issued.",
  },
  bea: {
    id: "bea",
    title: "BEA GDP revision schedule and vintage estimates",
    domain: "bea.gov",
    url: "https://www.bea.gov/help/faq/100",
    publisher: "U.S. Bureau of Economic Analysis",
    retrievedAt: "2026-11-28T05:55:00.000Z",
    excerpt:
      "Advance, second, and third estimates are followed by annual updates. The bureau publishes the vintage series rather than a single revised number.",
  },
  ons: {
    id: "ons",
    title: "ONS GDP revisions and the Blue Book",
    domain: "ons.gov.uk",
    url: "https://www.ons.gov.uk/economy/grossdomesticproductgdp",
    publisher: "Office for National Statistics",
    retrievedAt: "2026-11-28T05:58:00.000Z",
    excerpt:
      "The UK statistical office documents how quarterly GDP is revised through the Blue Book. Typical revisions are published as a distribution, not a single error bar.",
  },
  eurostat: {
    id: "eurostat",
    title: "Eurostat news release calendar and GDP estimate vintages",
    domain: "ec.europa.eu",
    url: "https://ec.europa.eu/eurostat",
    publisher: "Eurostat",
    retrievedAt: "2026-11-28T06:01:00.000Z",
    excerpt:
      "Flash estimates are explicitly provisional. Member-state coverage of the later vintage path is uneven, so a European average hides offices that do not publish one.",
  },
} satisfies Record<string, Source>;

export function pick(...ids: (keyof typeof sources)[]): Source[] {
  return ids.map((id) => sources[id]);
}
