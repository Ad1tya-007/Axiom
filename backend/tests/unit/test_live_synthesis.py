"""A live report JSON object must not escape synthesis as an uncaught KeyError."""

from __future__ import annotations

import json

import httpx
import pytest

from app.agents.providers.live_llm import LiveLlm
from app.agents.synthesizer import compose_draft
from app.core.config import load_settings
from app.domain.citations import ReportValidationError

_KEY = "sk-test-not-real"
_SOURCE = "11111111-1111-4111-8111-111111111111"


class _Source:
    def __init__(self) -> None:
        self.id = _SOURCE


class _Evidence:
    def __init__(self) -> None:
        self.source_id = _SOURCE
        self.support_status = "supported"
        self.passage = "Agents can improve accuracy."


def _settings() -> object:
    return load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )


def _cite(source_id: str) -> str:
    return "{{" + source_id + "}}"


def _valid_report() -> dict[str, object]:
    mark = _cite(_SOURCE)
    paragraph = f"Agents can improve accuracy on hard tasks. {mark}"
    return {
        "title": "Multi-agent trade-offs",
        "summary": paragraph,
        "markdown": f"# Multi-agent trade-offs\n\n{paragraph}\n",
        "blocks": [
            {"type": "heading", "text": "Executive summary"},
            {"type": "paragraph", "content": paragraph},
        ],
        "limitations": [],
    }


def _openai(payloads: list[object]) -> tuple[LiveLlm, dict[str, int]]:
    bodies = [item if isinstance(item, str) else json.dumps(item) for item in payloads]
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        assert request.url.host == "api.openai.com"
        assert _KEY.encode() not in request.content
        index = min(state["calls"] - 1, len(bodies) - 1)
        return httpx.Response(200, json={"choices": [{"message": {"content": bodies[index]}}]})

    return LiveLlm(_settings(), transport=httpx.MockTransport(handler)), state


def test_incomplete_live_json_is_repaired_into_a_cited_report() -> None:
    """gpt-4o-mini often omits blocks. That used to raise KeyError and never repair."""

    provider, state = _openai(
        [
            {"title": "Trade-offs", "summary": "See below."},
            _valid_report(),
        ]
    )
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 2
    assert _SOURCE in draft.markdown
    assert any(_SOURCE in str(block.get("text", "")) for block in draft.blocks)


def _sections_report() -> dict[str, object]:
    mark = _cite(_SOURCE)
    return {
        "title": "Autonomy and compounding error",
        "summary": "Increasing autonomy does not reliably improve performance.",
        "sections": [
            {
                "id": "findings",
                "heading": "Findings",
                "content": f"Single-agent gains often track extra inference-time compute. {mark}",
            },
            {
                "id": "conflict",
                "title": "Contradictory findings",
                "paragraphs": [f"Some fixed-role multi-agent setups still help. {mark}"],
            },
            {
                "heading": "Open research problems",
                "text": "How to separate reasoning gains from extra compute is open.",
            },
        ],
        "limitations": ["The evidence is uneven across tasks."],
    }


def test_sectioned_live_report_keeps_citations_in_the_body() -> None:
    """A complex answer often arrives as sections, which the schema used to drop."""

    provider, state = _openai([_sections_report()])
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    assert _SOURCE in draft.markdown
    assert any(_SOURCE in str(block.get("text", "")) for block in draft.blocks)
    assert any(block.get("text") == "Findings" for block in draft.blocks)


def test_body_string_and_block_map_are_accepted() -> None:
    mark = _cite(_SOURCE)
    prose = f"Hierarchical setups add cost without a reliable accuracy gain. {mark}"
    provider, state = _openai(
        [
            {
                "title": "Autonomy",
                "summary": "See the body.",
                "body": prose,
            }
        ]
    )
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    assert _SOURCE in draft.markdown

    mapped, mapped_state = _openai(
        [
            {
                "title": "Autonomy",
                "summary": "Mapped.",
                "blocks": {"findings": prose},
            }
        ]
    )
    mapped_draft = compose_draft(
        mapped,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert mapped_state["calls"] == 1
    assert _SOURCE in mapped_draft.markdown


def test_callout_with_only_text_gets_body_title_and_tone() -> None:
    """Models often emit callouts as {type, text}; the UI reads body/title/tone."""

    mark = _cite(_SOURCE)
    prose = f"Qualitative metrics belong next to completion rates. {mark}"
    provider, state = _openai(
        [
            {
                "title": "Multi-agent evaluation",
                "summary": prose,
                "blocks": [
                    {"type": "heading", "text": "Beyond Task-Based Metrics"},
                    {"type": "callout", "text": prose},
                ],
                "limitations": [],
            }
        ]
    )
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    callout = next(block for block in draft.blocks if block.get("type") == "callout")
    assert callout.get("body") == prose
    assert callout.get("title") == "Note"
    assert callout.get("tone") == "findings"
    assert "text" not in callout
    headings = [block for block in draft.blocks if block.get("type") == "heading"]
    assert any(
        block.get("text") == "Beyond Task-Based Metrics"
        and block.get("id") == "beyond-task-based-metrics"
        for block in headings
    )
    assert [
        block.get("id") for block in headings if block.get("level") != 3
    ] == ["summary", "findings", "evidence", "conflict", "limits", "sources"]


def test_bad_citation_in_sections_is_still_rejected() -> None:
    mark = _cite("does-not-exist")
    payload = {
        "title": "Autonomy",
        "summary": "Cited badly.",
        "sections": [{"heading": "Findings", "content": f"A claim. {mark}"}],
        "limitations": [],
    }
    provider, state = _openai([payload, payload])
    with pytest.raises(ReportValidationError, match="unknown citation") as raised:
        compose_draft(
            provider,
            evidence=[_Evidence()],
            sources=[_Source()],
            issues=[],
            simulated=False,
        )
    assert state["calls"] == 2
    message = str(raised.value)
    assert "input_value" not in message
    assert "missing the body" not in message


def test_two_incomplete_live_reports_stop_without_the_raw_document() -> None:
    provider, state = _openai(
        [
            {"title": "Trade-offs", "summary": "See below."},
            {"title": "Still incomplete", "summary": "No body."},
        ]
    )
    with pytest.raises(ReportValidationError, match="missing the body") as raised:
        compose_draft(
            provider,
            evidence=[_Evidence()],
            sources=[_Source()],
            issues=[],
            simulated=False,
        )
    assert state["calls"] == 2
    message = str(raised.value)
    assert "input_value" not in message
    assert _KEY not in message
    assert "Trade-offs" not in message
