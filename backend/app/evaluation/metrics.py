"""Deterministic evaluation metrics. Unscored questions stay empty, not zero."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.citations import check_citation
from app.evaluation.dataset import SUITE_VERSION, BenchmarkQuestion

_CITE = re.compile(r"\{\{([^{}]+)\}\}")

METHODOLOGY: tuple[str, ...] = (
    "Task completion is deterministic: completed evaluation runs divided by evaluation runs that reached a terminal status. Not-run questions are outside the denominator.",
    "Evidence coverage is deterministic: for benchmark questions, a required fact counts when its text is a substring of accepted evidence or at least half of its words overlap that evidence; for user research runs, accepted evidence passages are divided by total collected evidence passages.",
    "Citation precision is deterministic: cited claims that pass the citation validator, divided by cited claims checked.",
    "Citation completeness is deterministic: factual claims that carry a valid citation, divided by factual claims the rubric marks as factual.",
    "Recovery success counts injected-fault runs that reached COMPLETED, FAILED, or CANCELLED, over injected-fault runs that have started. A run left RUNNING is not recovered.",
    "Cost is a token estimate, not provider cost, when the run recorded no provider cost.",
    "History is one point per finished suite execution, labeled S1, S2, and so on (or R1, R2, and so on for user research runs). Unfinished suites are omitted.",
)


@dataclass(frozen=True)
class QuestionScore:
    """One terminal evaluation question. Absent questions are not scored."""

    status: str
    completion: str
    citation_supported: int
    citation_sampled: int
    facts_supported: int
    facts_required: int
    tool_calls: int
    completed: bool
    recovery: str = "—"


def fact_supported(fact: str, passages: Sequence[str]) -> bool:
    """True when the fact is a substring or at least half its words overlap a passage."""

    needle = " ".join(fact.casefold().split())
    if not needle:
        return False
    fact_tokens = needle.split()
    for passage in passages:
        haystack = " ".join(passage.casefold().split())
        if needle in haystack:
            return True
        have = set(haystack.split())
        overlap = sum(1 for token in fact_tokens if token in have) / len(fact_tokens)
        if overlap >= 0.5:
            return True
    return False


def coverage_counts(facts: Sequence[str], passages: Sequence[str]) -> tuple[int, int]:
    supported = sum(1 for fact in facts if fact_supported(fact, passages))
    return supported, len(facts)


def citation_tokens(text: str) -> list[str]:
    return _CITE.findall(text)


def citation_precision(
    tokens: Sequence[str],
    evidence: Sequence[object],
    sources: Sequence[object],
) -> tuple[int, int]:
    """Cited claims that pass the validator, over cited claims checked."""

    by_source = {str(_attr(source, "id")): source for source in sources}
    passing = 0
    for token in tokens:
        source = by_source.get(token)
        if source is None:
            continue
        rows = [row for row in evidence if str(_attr(row, "source_id")) == token]
        if any(_citation_ok(row, source) for row in rows):
            passing += 1
    return passing, len(tokens)


def completeness_counts(
    facts: Sequence[str],
    passages_by_source: dict[str, list[str]],
    cited_source_ids: set[str],
) -> tuple[int, int]:
    """Factual rubric claims that sit on a cited, supporting source."""

    cited = 0
    for fact in facts:
        for source_id in cited_source_ids:
            if fact_supported(fact, passages_by_source.get(source_id, [])):
                cited += 1
                break
    return cited, len(facts)


def rubric_status(
    *,
    completed: bool,
    facts_supported: int,
    facts_required: int,
    citation_supported: int,
    citation_sampled: int,
) -> str:
    if not completed:
        return "failed"
    facts_closed = facts_required > 0 and facts_supported == facts_required
    citations_closed = citation_sampled == 0 or citation_supported == citation_sampled
    if facts_closed and citations_closed and citation_supported == citation_sampled:
        return "passed"
    if facts_supported > 0 or citation_supported > 0:
        return "partial"
    return "failed"


def assemble_fixture(
    questions: Sequence[BenchmarkQuestion],
    scores: dict[str, QuestionScore],
    history: Sequence[float],
    *,
    provider_cost: bool,
    recovery: Sequence[dict[str, object]] | None = None,
    cost_display: str | None = None,
    cost_detail: str | None = None,
) -> dict[str, object]:
    """The EvaluationFixture shape, plus the methodology sentences."""

    scored = [scores[item.id] for item in questions if item.id in scores]
    completion_num = sum(1 for item in scored if item.completion == "yes")
    precision_num = sum(item.citation_supported for item in scored)
    precision_den = sum(item.citation_sampled for item in scored)
    coverage_num = sum(item.facts_supported for item in scored)
    coverage_den = sum(item.facts_required for item in scored)
    cost_hint = "provider cost" if provider_cost else "token estimate, not provider cost"
    bars = list(recovery or [])
    recovered = sum(int(bar["recovered"]) for bar in bars)
    fault_total = sum(int(bar["total"]) for bar in bars)
    cost_metric = _metric("cost", "Cost", 0, 0, cost_hint)
    if cost_display is not None:
        cost_metric["displayValue"] = cost_display
    if cost_detail is not None:
        cost_metric["detail"] = cost_detail
    payload: dict[str, object] = {
        "suiteVersion": SUITE_VERSION,
        "methodology": list(METHODOLOGY),
        "metrics": [
            _metric(
                "completion",
                "Task completion",
                completion_num,
                len(scored),
                "Completed evaluation runs divided by evaluation runs that reached a terminal status. Not-run questions are outside this denominator.",
            ),
            _metric(
                "precision",
                "Citation precision",
                precision_num,
                precision_den,
                "Cited claims that pass the citation validator, divided by cited claims checked.",
            ),
            _metric(
                "coverage",
                "Evidence coverage",
                coverage_num,
                coverage_den,
                "Required facts supported by accepted evidence, divided by required facts in scored questions.",
            ),
            _metric(
                "recovery",
                "Recovery success",
                recovered,
                fault_total,
                "Injected-fault runs that reached a terminal status, over injected-fault runs that have started. A run left RUNNING is not recovered.",
            ),
            cost_metric,
        ],
        "history": [
            {"label": f"S{index}", "completion": rate}
            for index, rate in enumerate(history, start=1)
        ],
        "recovery": bars,
        "efficiency": [
            {
                "id": item.id,
                "toolCalls": scores[item.id].tool_calls,
                "citationPrecision": _ratio(
                    scores[item.id].citation_supported,
                    scores[item.id].citation_sampled,
                ),
                "coverage": _ratio(scores[item.id].facts_supported, scores[item.id].facts_required),
            }
            for item in questions
            if item.id in scores and scores[item.id].completed
        ],
        "benchmarks": [_benchmark(item, scores.get(item.id)) for item in questions],
    }
    return payload


def _metric(
    metric_id: str,
    label: str,
    numerator: int,
    denominator: int,
    hint: str,
) -> dict[str, object]:
    return {
        "id": metric_id,
        "label": label,
        "numerator": numerator,
        "denominator": denominator,
        "hint": hint,
    }


def _benchmark(question: BenchmarkQuestion, score: QuestionScore | None) -> dict[str, object]:
    if score is None:
        return {
            "id": question.id,
            "question": question.question,
            "category": question.category,
            "completion": None,
            "citation": None,
            "recovery": "—",
            "status": "not_run",
            "notes": "Not run",
            "rubric": question.rubric,
        }
    return {
        "id": question.id,
        "question": question.question,
        "category": question.category,
        "completion": score.completion,
        "citation": {
            "supported": score.citation_supported,
            "sampled": score.citation_sampled,
        },
        "recovery": score.recovery,
        "status": score.status,
        "notes": _notes(score),
        "rubric": question.rubric,
    }


def _notes(score: QuestionScore) -> str:
    if score.status == "passed":
        return "Required facts were supported and the checked citations passed."
    if score.status == "partial":
        return "Some required facts or citations passed, and the rest did not."
    if score.completion == "yes":
        return "The run completed and the rubric did not pass."
    return "The run did not complete."


def _ratio(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def _citation_ok(evidence: object, source: object) -> bool:
    return check_citation(
        passage=str(_attr(evidence, "passage")),
        excerpt=str(_attr(source, "excerpt")),
        evidence_url=str(_attr(source, "url")),
        source_url=str(_attr(source, "url")),
        source_in_run=True,
        content_hash=str(_attr(source, "content_hash") or ""),
        retrieved_at=_attr(source, "retrieved_at"),
    ).ok


def _attr(item: object, name: str) -> object:
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)
