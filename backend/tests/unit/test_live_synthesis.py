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
