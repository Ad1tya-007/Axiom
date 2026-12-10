"""Per-run model selection reaches LiveLlm and leaves demo mode unchanged."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from app.agents.providers import DemoProvider, LiveResearchProvider, get_provider
from app.agents.providers.live_llm import LiveLlm
from app.agents.supervisor import plan
from app.core.config import load_settings
from app.domain.schemas import CreateRunRequest, RunConfig, SUPPORTED_MODELS, WebSearchInput, parse_run_config

_KEY = "sk-test-not-real"


def _live_settings(default_model: str = "gpt-4o-mini"):
    return load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": default_model,
        }
    )


@pytest.mark.parametrize("model", SUPPORTED_MODELS)
def test_run_config_accepts_each_supported_model(model: str) -> None:
    req = CreateRunRequest.model_validate(
        {
            "question": "How do memory architectures compare?",
            "config": {
                "depth": "standard",
                "sources": "mixed",
                "budget": "standard",
                "model": model,
            },
        }
    )
    assert req.config.model == model
    parsed = parse_run_config(req.config.model_dump())
    assert parsed.model == model


@pytest.mark.parametrize("bad_model", ["", "o1-preview", "claude-3", "gpt-999"])
def test_run_config_rejects_unsupported_model(bad_model: str) -> None:
    with pytest.raises(ValidationError):
        RunConfig.model_validate(
            {
                "depth": "standard",
                "sources": "mixed",
                "budget": "standard",
                "model": bad_model,
            }
        )


def test_live_llm_uses_run_model_override_and_clean_payload() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps({"query": "h-mem", "max_results": 1})}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    llm = LiveLlm(_live_settings("gpt-4o-mini"), transport=httpx.MockTransport(handler), model="gpt-4.1")
    result = llm.complete_structured(WebSearchInput, [{"role": "user", "content": "h-mem"}])
    assert isinstance(result, WebSearchInput)
    assert len(seen) == 1
    assert seen[0]["model"] == "gpt-4.1"
    assert seen[0]["response_format"] == {"type": "json_object"}
    assert set(seen[0]) == {"model", "messages", "response_format"}


def test_live_llm_falls_back_to_settings_then_default() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen.append(str(body["model"]))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"query": "q", "max_results": 1})}}]},
        )

    transport = httpx.MockTransport(handler)
    LiveLlm(_live_settings("gpt-4o"), transport=transport).complete_structured(
        WebSearchInput, [{"role": "user", "content": "q"}]
    )
    LiveLlm(_live_settings(""), transport=transport).complete_structured(
        WebSearchInput, [{"role": "user", "content": "q"}]
    )
    assert seen == ["gpt-4o", "gpt-4o-mini"]


def test_get_provider_passes_model_in_live_mode_and_ignores_in_demo() -> None:
    live = get_provider(_live_settings("gpt-4o-mini"), model="gpt-4.1")
    assert isinstance(live, LiveResearchProvider)
    assert live._llm._model == "gpt-4.1"

    demo = get_provider(load_settings({}), model="gpt-4.1")
    assert isinstance(demo, DemoProvider)


def test_supervisor_plan_requests_provider_with_configured_model(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[str | None] = []
    demo = DemoProvider()

    def fake_get_provider(*, model: str | None = None):
        recorded.append(model)
        return demo

    monkeypatch.setattr("app.agents.supervisor.get_provider", fake_get_provider)
    config = RunConfig(depth="survey", sources="primary", budget="standard", model="gpt-4.1")
    planned = plan("How do memory architectures compare?", config)
    assert planned.plan.tasks
    assert recorded == ["gpt-4.1"]
