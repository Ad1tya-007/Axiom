"""Twenty fixed benchmark questions. The suite version starts at axiom-rubric-1."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SUITE_VERSION = "axiom-rubric-1"
Category = Literal["Technical", "Factual", "Science", "History", "Current"]
Freshness = Literal["required", "not_required"]


class BenchmarkQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^b\d{2}$")
    question: str
    category: Category
    reference: str
    required_facts: list[str] = Field(min_length=1)
    source_expectations: str
    freshness: Freshness
    citation_expectations: str
    rubric: str
    suite_version: str


def _question(
    question_id: str,
    category: Category,
    question: str,
    reference: str,
    facts: list[str],
    source_expectations: str,
    citation_expectations: str,
    rubric: str,
    *,
    freshness: Freshness = "not_required",
) -> BenchmarkQuestion:
    return BenchmarkQuestion(
        id=question_id,
        question=question,
        category=category,
        reference=reference,
        required_facts=facts,
        source_expectations=source_expectations,
        freshness=freshness,
        citation_expectations=citation_expectations,
        rubric=rubric,
        suite_version=SUITE_VERSION,
    )


QUESTIONS: tuple[BenchmarkQuestion, ...] = (
    _question(
        "b01",
        "Technical",
        "Compare checkpoint replay in two durable workflow engines when a worker dies after a tool returns.",
        "Engine docs on replay boundaries and idempotent commits.",
        ["A completed task is not run again.", "A tool can return before its commit is stored."],
        "Primary docs from the engines, not a product landing page.",
        "Cite the passage that states the replay boundary.",
        "Name the replay boundary, the idempotency key, and what is not exactly-once.",
    ),
    _question(
        "b02",
        "Technical",
        "How does a write-ahead log let a database replay a committed record after a crash?",
        "Database internals references on write-ahead logging.",
        ["A committed record is replayed from the log.", "An uncommitted change is not reported as durable."],
        "A manual or a paper that defines the log rule.",
        "The durability claim needs a citation to the log rule.",
        "Separate the commit record from pages that were still dirty.",
    ),
    _question(
        "b03",
        "Technical",
        "What does a task lease prevent when two workers can see the same ready task?",
        "Scheduler descriptions of leases and fencing.",
        ["Only one worker holds a live lease.", "A stale lease can be claimed again."],
        "An engineering note that names the lease, not a marketing summary.",
        "Cite the sentence that says what happens when the lease expires.",
        "Do not describe the lease as a lock that survives a dead worker forever.",
    ),
    _question(
        "b04",
        "Technical",
        "How do idempotency keys collapse a repeated tool call into one stored result?",
        "API docs that define an idempotency key.",
        ["The same key returns the stored result.", "A second call does not insert a second row."],
        "The service's own key documentation.",
        "Cite the key format or the uniqueness rule.",
        "A repeated external call can still have happened. The stored row is one.",
    ),
    _question(
        "b05",
        "Factual",
        "What did the operator and two later writeups each say about a grid-scale battery outage?",
        "The operator notice plus two independent writeups.",
        ["The operator notice has a date.", "Later commentary is not the same document as the notice."],
        "One primary notice and two secondary writeups.",
        "Dates in the report must match the notice that is cited.",
        "Separate operator statements from later commentary.",
    ),
    _question(
        "b06",
        "Factual",
        "Which public figures does a national statistics office publish for household internet access, and for which year?",
        "The statistics office table, not a news recap.",
        ["The figure names a year.", "The office is the publisher of the table."],
        "The statistics office or its table download.",
        "The year and the figure share a citation.",
        "Do not swap a news recap for the table.",
    ),
    _question(
        "b07",
        "Factual",
        "What did two independent outlets report about the cause of a public transit signal failure?",
        "Contemporaneous reports from two outlets.",
        ["Each outlet is named.", "A cause that only one outlet states is marked as single-source."],
        "Two outlets, not two copies of the same wire story.",
        "A single-source cause stays labeled as single-source.",
        "Do not merge the two reports into one unnamed source.",
    ),
    _question(
        "b08",
        "Factual",
        "What is the stated capacity of a named public reservoir, and which agency publishes that number?",
        "The agency's own reservoir sheet.",
        ["The capacity has a unit.", "The agency is named."],
        "The agency that operates or measures the reservoir.",
        "The capacity and the agency share a citation.",
        "A round number without the agency fails the question.",
    ),
    _question(
        "b09",
        "Science",
        "How do current reviews describe the evidence on caffeine and sleep, without telling a reader what to do?",
        "Review articles from reputable scientific sources.",
        ["Reviews describe evidence rather than a personal plan.", "Limits of the evidence are stated."],
        "Review articles, not a retailer page.",
        "A dose or effect claim needs the review that states it.",
        "Explain the evidence from reputable sources. The report is not medical advice.",
    ),
    _question(
        "b10",
        "Science",
        "How do reviews summarize the evidence on creatine and sleep, and which limits do they name?",
        "Peer-reviewed reviews.",
        ["The review names a population or a study type.", "An unanswered limit is stated."],
        "Reviews rather than supplement marketing.",
        "Cite the review for each effect that the report states.",
        "Use reputable sources and state the limits. The report is not medical advice.",
    ),
    _question(
        "b11",
        "Science",
        "What do systematic reviews say the evidence can and cannot show about screen time and adolescent sleep?",
        "Systematic reviews.",
        ["A systematic review is identified.", "The report names something the evidence does not show."],
        "Systematic reviews or evidence summaries from a scientific publisher.",
        "Each claim about an effect cites the review.",
        "Keep the explanation descriptive. The report is not medical advice.",
    ),
    _question(
        "b12",
        "Science",
        "How do scientific summaries describe the evidence on vitamin D measurement, including disagreement between assays?",
        "Laboratory or clinical-review summaries.",
        ["Two assays can disagree.", "The summary is not a dosing instruction."],
        "A methods paper or a scientific review.",
        "The disagreement cites the source that reports it.",
        "Explain the measurement evidence. The report is not medical advice.",
    ),
    _question(
        "b13",
        "History",
        "How was relief administered after the 1927 Mississippi flood, and where do accounts disagree on federal versus local action?",
        "Contemporary records or historians using them.",
        ["Federal and local action are distinguished.", "A disagreement is stated as a disagreement."],
        "At least two historians or contemporary records.",
        "A population or spending figure needs its record.",
        "Do not smooth a conflict the sources leave open.",
    ),
    _question(
        "b14",
        "History",
        "How did colonial census categories in British India change between 1871 and 1931?",
        "The census volumes for category names.",
        ["A category name comes from a census volume.", "A later textbook is not the source of the name."],
        "Census volumes, not a later textbook summary, for the category names.",
        "Cite the volume for each category name.",
        "Use the census volumes for the names.",
    ),
    _question(
        "b15",
        "History",
        "What did two contemporary accounts say the 1906 San Francisco relief committees actually distributed?",
        "Contemporary relief accounts.",
        ["The committees are named.", "A quantity is tied to an account."],
        "Contemporary accounts rather than a modern listicle.",
        "Each quantity cites the account it comes from.",
        "Do not invent a total the accounts do not add up.",
    ),
    _question(
        "b16",
        "History",
        "How do historians differ on whether the 1873 Vienna market break caused or followed the banking suspensions?",
        "Two historians.",
        ["The order of events is the disagreement.", "Both sides are attributed."],
        "Two historians who take different orders.",
        "Each side cites its historian.",
        "Do not pick a winner the sources do not settle.",
    ),
    _question(
        "b17",
        "Current",
        "Which public model cards released this quarter report a citation-task number a third party can recompute?",
        "Model cards dated in the current quarter.",
        ["The card identifies a public split or item set.", "A private slice is not treated as recomputable."],
        "The model card or the public split it names.",
        "A score counts only with the card that publishes the split.",
        "A score counts only when the item set or a public split is identified.",
        freshness="required",
    ),
    _question(
        "b18",
        "Current",
        "What did the vendor's release notes this month change about a public API's default timeout?",
        "The vendor's release notes for this month.",
        ["The note has a month.", "The old and new defaults are both stated when the note states them."],
        "The vendor's own release notes.",
        "Cite the note for the default that changed.",
        "Ignore undated blog recaps.",
        freshness="required",
    ),
    _question(
        "b19",
        "Current",
        "Which browser versions does the current MDN page list as supporting a named web platform feature?",
        "The current MDN compatibility table.",
        ["The page is the compatibility table.", "A version number is quoted from that table."],
        "The current MDN page, not a cached screenshot without a date.",
        "Cite the table for each version number.",
        "A version without the table fails the question.",
        freshness="required",
    ),
    _question(
        "b20",
        "Current",
        "What is the latest published patch version of a named open-source database, and where is that version announced?",
        "The project's current release announcement.",
        ["The version is a patch version.", "The announcement is the project's own."],
        "The project release page or its tagged notes.",
        "Cite the announcement for the version number.",
        "A mirror or a news brief is not the announcement.",
        freshness="required",
    ),
)

BY_ID: dict[str, BenchmarkQuestion] = {item.id: item for item in QUESTIONS}


def question_by_id(question_id: str) -> BenchmarkQuestion | None:
    return BY_ID.get(question_id)
