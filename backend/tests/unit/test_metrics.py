"""Metric arithmetic stays deterministic and does not invent zeros for unscored rows."""

import json

from app.evaluation.dataset import QUESTIONS
from app.evaluation.metrics import (
    QuestionScore,
    assemble_fixture,
    fact_supported,
)
from app.evaluation.runner import score_from_run


def _score(**overrides: object) -> QuestionScore:
    values: dict[str, object] = {
        "status": "passed",
        "completion": "yes",
        "citation_supported": 1,
        "citation_sampled": 1,
        "facts_supported": 2,
        "facts_required": 2,
        "tool_calls": 4,
        "completed": True,
    }
    values.update(overrides)
    return QuestionScore(**values)  # type: ignore[arg-type]


def test_substring_and_overlap_decide_coverage() -> None:
    assert fact_supported("replay boundary", ["The replay boundary is stored."])
    assert fact_supported("alpha beta gamma delta", ["alpha beta and something else"])
    assert not fact_supported("alpha beta gamma delta", ["alpha only"])
    assert not fact_supported("missing fact", ["unrelated passage"])


def test_empty_suite_leaves_not_run_outside_the_denominator() -> None:
    payload = assemble_fixture(QUESTIONS, {}, [], provider_cost=False)
    metrics = {item["id"]: item for item in payload["metrics"]}
    assert metrics["completion"]["numerator"] == 0
    assert metrics["completion"]["denominator"] == 0
    assert metrics["precision"]["denominator"] == 0
    assert metrics["coverage"]["denominator"] == 0
    assert metrics["recovery"]["numerator"] == 0
    assert metrics["recovery"]["denominator"] == 0
    assert metrics["cost"]["hint"] == "token estimate, not provider cost"
    assert payload["history"] == []
    assert payload["recovery"] == []
    assert payload["efficiency"] == []
    assert len(payload["benchmarks"]) == 20
    assert all(row["status"] == "not_run" for row in payload["benchmarks"])
    assert all(row["completion"] is None for row in payload["benchmarks"])
    assert all(row["citation"] is None for row in payload["benchmarks"])
    assert all(row["recovery"] == "—" for row in payload["benchmarks"])
    assert all(row["notes"] == "Not run" for row in payload["benchmarks"])
    text = json.dumps(payload)
    assert "17 / 20" not in text
    assert "Six fixture windows" not in text
    assert "sample-rubric" not in text


def test_one_scored_question_does_not_zero_fill_the_rest() -> None:
    payload = assemble_fixture(
        QUESTIONS,
        {"b01": _score(citation_supported=1, citation_sampled=2, facts_supported=1, facts_required=2, status="partial")},
        [1.0],
        provider_cost=False,
    )
    metrics = {item["id"]: item for item in payload["metrics"]}
    assert metrics["completion"]["numerator"] == 1
    assert metrics["completion"]["denominator"] == 1
    assert metrics["precision"] == {
        "id": "precision",
        "label": "Citation precision",
        "numerator": 1,
        "denominator": 2,
        "hint": "Cited claims that pass the citation validator, divided by cited claims checked.",
    }
    assert metrics["coverage"]["numerator"] == 1
    assert metrics["coverage"]["denominator"] == 2
    rows = {row["id"]: row for row in payload["benchmarks"]}
    assert rows["b01"]["status"] == "partial"
    assert rows["b01"]["completion"] == "yes"
    assert rows["b01"]["citation"] == {"supported": 1, "sampled": 2}
    assert rows["b01"]["recovery"] == "—"
    assert rows["b02"]["status"] == "not_run"
    assert rows["b02"]["citation"] is None
    assert rows["b02"]["notes"] == "Not run"
    assert payload["history"] == [{"label": "S1", "completion": 1.0}]
    assert payload["efficiency"] == [
        {"id": "b01", "toolCalls": 4, "citationPrecision": 0.5, "coverage": 0.5}
    ]
    assert "deterministic" in " ".join(payload["methodology"])


def test_failed_run_stays_out_of_efficiency() -> None:
    question = QUESTIONS[0]
    scored = score_from_run(
        question,
        status="FAILED",
        evidence=[],
        sources=[],
        report_text="",
        tool_calls=3,
    )
    assert scored.status == "failed"
    assert scored.completion == "no"
    assert scored.citation_sampled == 0
    payload = assemble_fixture(QUESTIONS, {question.id: scored}, [0.0], provider_cost=False)
    assert payload["efficiency"] == []
    row = next(item for item in payload["benchmarks"] if item["id"] == question.id)
    assert row["citation"] == {"supported": 0, "sampled": 0}
    assert row["status"] == "failed"
