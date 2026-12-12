import pytest

from app.agents.synthesizer import Draft, compose_draft
from app.domain.citations import ReportValidationError, validate_report


class _Source:
    def __init__(self, source_id: str) -> None:
        self.id = source_id


class _Evidence:
    def __init__(self, source_id: str, support_status: str = "supported") -> None:
        self.source_id = source_id
        self.support_status = support_status


def test_unknown_citation_token_fails() -> None:
    with pytest.raises(ReportValidationError, match="does-not-exist"):
        validate_report(
            markdown="A claim. {{does-not-exist}}",
            blocks=[{"type": "paragraph", "text": "A claim. {{does-not-exist}}"}],
            limitations=[],
            sources=[_Source("real-source")],
            evidence=[_Evidence("real-source")],
        )


def test_multiple_unknown_citation_tokens_are_all_listed() -> None:
    with pytest.raises(ReportValidationError) as raised:
        validate_report(
            markdown="Claims {{bad-one}} and {{bad-two}} and {{bad-one}}.",
            blocks=[{"type": "paragraph", "text": "Claims {{bad-one}} and {{bad-two}}."}],
            limitations=[],
            sources=[_Source("real-source")],
            evidence=[_Evidence("real-source")],
        )
    message = str(raised.value)
    assert "unknown citation" in message
    assert "bad-one" in message
    assert "bad-two" in message


def test_unknown_citation_in_table_column_fails() -> None:
    with pytest.raises(ReportValidationError, match="bad-col"):
        validate_report(
            markdown="No inline cite.",
            blocks=[{"type": "table", "columns": ["Metric {{bad-col}}"], "rows": [["1"]]}],
            limitations=[],
            sources=[_Source("real-source")],
            evidence=[_Evidence("real-source")],
        )


def test_real_source_id_passes() -> None:
    validate_report(
        markdown="A claim. {{real-source}}",
        blocks=[{"type": "paragraph", "text": "A claim. {{real-source}}"}],
        limitations=[],
        sources=[_Source("real-source")],
        evidence=[_Evidence("real-source")],
    )


class _AlwaysUnknown:
    def __init__(self) -> None:
        self.calls = 0
        self.messages: list[list[dict[str, str]]] = []

    def complete_structured(self, schema: object, messages: list[dict[str, str]], *, fault: str | None = None) -> Draft:
        del schema, fault
        self.calls += 1
        self.messages.append(list(messages))
        return Draft(
            title="Bad",
            summary="Bad",
            markdown="A claim. {{does-not-exist}}",
            blocks=[{"type": "paragraph", "text": "A claim. {{does-not-exist}}"}],
            limitations=[],
        )


def test_second_repair_is_not_attempted() -> None:
    provider = _AlwaysUnknown()
    with pytest.raises(ReportValidationError):
        compose_draft(
            provider,
            evidence=[_Evidence("real-source")],
            sources=[_Source("real-source")],
            issues=[],
            simulated=True,
        )
    assert provider.calls == 2
    assert "Validation errors" in provider.messages[1][1]["content"]
    assert "does-not-exist" not in provider.messages[0][0]["content"]
