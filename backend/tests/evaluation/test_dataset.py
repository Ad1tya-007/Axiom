"""The benchmark set is fixed: twenty questions, four in each category."""

from collections import Counter

from app.evaluation.dataset import QUESTIONS, SUITE_VERSION


def test_dataset_has_twenty_unique_rows() -> None:
    ids = [item.id for item in QUESTIONS]
    assert ids == [f"b{index:02d}" for index in range(1, 21)]
    assert len(set(ids)) == 20
    counts = Counter(item.category for item in QUESTIONS)
    assert counts == {
        "Technical": 4,
        "Factual": 4,
        "Science": 4,
        "History": 4,
        "Current": 4,
    }
    for item in QUESTIONS:
        assert item.required_facts
        assert item.rubric
        assert item.suite_version == SUITE_VERSION
        assert item.reference
        assert item.source_expectations
        assert item.citation_expectations
    science = [item for item in QUESTIONS if item.category == "Science"]
    assert science
    assert all("not medical advice" in item.rubric.lower() for item in science)
    current = [item for item in QUESTIONS if item.category == "Current"]
    assert current
    assert all(item.freshness == "required" for item in current)
