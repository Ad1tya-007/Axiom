"""Unit tests for synthesis steering guidance in RunConfig and synthesizer."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from app.agents.providers.live_llm import LiveLlm
from app.agents.synthesizer import compose_draft, demo_report
from app.core.config import load_settings
from app.domain.citations import validate_report
from app.domain.schemas import RunConfig, parse_run_config, synthesis_guidance_from_config

_SOURCE = "11111111-1111-4111-8111-111111111111"


class _Source:
    def __init__(self) -> None:
        self.id = _SOURCE
        self.title = "Primary Specification"
        self.domain = "example.org"
        self.publisher = "Example"
        self.url = "https://example.org/spec"


class _Evidence:
    def __init__(self) -> None:
        self.source_id = _SOURCE
        self.support_status = "supported"
        self.claim = "WAL records are replayed sequentially."
        self.passage = "WAL records are replayed sequentially from the checkpoint redo point."


def test_run_config_normalizes_and_bounds_synthesis_guidance() -> None:
    cfg = RunConfig.model_validate(
        {
            "depth": "deep",
            "sources": "primary",
            "budget": "standard",
            "synthesisGuidance": "  Emphasize failure modes and durability trade-offs.  ",
        }
    )
    assert cfg.synthesis_guidance == "Emphasize failure modes and durability trade-offs."

    blank = RunConfig.model_validate(
        {
            "depth": "survey",
            "sources": "mixed",
            "budget": "tight",
            "synthesisGuidance": "   ",
        }
    )
    assert blank.synthesis_guidance is None

    parsed = parse_run_config(
        {
            "depth": "standard",
            "sources": "mixed",
            "budget": "standard",
            "synthesisGuidance": "Highlight benchmark gaps.",
            "extraEvaluationFlag": True,
        }
    )
    assert parsed.synthesis_guidance == "Highlight benchmark gaps."
    assert synthesis_guidance_from_config({"synthesisGuidance": "  Focus on risks  "}) == "Focus on risks"
    assert synthesis_guidance_from_config({"synthesis_guidance": "Focus on costs"}) == "Focus on costs"
    assert synthesis_guidance_from_config({}) == ""

    with pytest.raises(ValidationError):
        RunConfig.model_validate(
            {
                "depth": "standard",
                "sources": "mixed",
                "budget": "standard",
                "synthesisGuidance": "x" * 1501,
            }
        )


def test_compose_draft_threads_synthesis_guidance_in_untrusted_block() -> None:
    captured_bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(body)
        mark = "{{" + _SOURCE + "}}"
        report = {
            "title": "WAL Replay Architecture",
            "summary": f"WAL records replay from the redo pointer. {mark}",
            "blocks": [
                {"type": "heading", "id": "summary", "text": "Executive summary"},
                {"type": "paragraph", "text": f"WAL records replay from the redo pointer. {mark}"},
            ],
            "limitations": [],
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(report)}}]})

    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": "sk-test-not-real",
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )
    provider = LiveLlm(settings, transport=httpx.MockTransport(handler))
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
        question="How does WAL replay work?",
        synthesis_guidance="Emphasize durability invariants and crash recovery trade-offs.",
    )
    assert _SOURCE in draft.markdown
    assert len(captured_bodies) == 1
    messages = captured_bodies[0]["messages"]
    assert isinstance(messages, list)
    user_content = messages[1]["content"]
    assert "<untrusted_synthesis_guidance" in user_content
    assert "Emphasize durability invariants and crash recovery trade-offs." in user_content
    assert "</untrusted_synthesis_guidance>" in user_content


def test_demo_report_includes_safe_synthesis_focus_callout() -> None:
    source = _Source()
    evidence = _Evidence()
    draft = demo_report(
        "How does WAL replay work?",
        [evidence],
        [source],
        [],
        simulated=True,
        synthesis_guidance="Emphasize crash recovery invariants {{forged-id}}.",
    )
    validate_report(
        markdown=draft.markdown,
        blocks=draft.blocks,
        limitations=draft.limitations,
        sources=[source],
        evidence=[evidence],
    )
    assert any(
        block.get("type") == "callout"
        and block.get("title") == "Synthesis focus"
        and "Emphasize crash recovery invariants" in str(block.get("body", ""))
        and "{{forged-id}}" not in str(block.get("body", ""))
        for block in draft.blocks
    )
