"""Live OpenAI and Tavily adapters. The network smoke stays opt-in."""

from __future__ import annotations

import json
import logging
import os

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.agents.providers import LiveResearchProvider, get_provider
from app.agents.providers.demo import DemoProvider
from app.agents.providers.live_llm import LiveLlm, ProviderCallError, UnsupportedProvider
from app.agents.providers.live_search import LiveSearch
from app.core.config import Settings, load_settings
from app.domain.schemas import WebSearchInput

_SECRET = "sk-live-secret"
_SEARCH_SECRET = "tvly-live-secret"


def _settings(**overrides: str) -> Settings:
    env = {
        "AXIOM_DEMO_MODE": "false",
        "LLM_API_KEY": _SECRET,
        "SEARCH_API_KEY": _SEARCH_SECRET,
        "LLM_PROVIDER": "openai",
        "SEARCH_PROVIDER": "tavily",
        "LLM_MODEL": "gpt-4o-mini",
    }
    env.update(overrides)
    return load_settings(env)


def _live_ready() -> bool:
    if os.environ.get("AXIOM_LIVE_SMOKE") != "1":
        return False
    settings = load_settings()
    return bool(settings.llm_api_key.get_secret_value() and settings.search_api_key.get_secret_value())


def test_openai_parses_a_schema_and_logs_tokens_without_the_key(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {_SECRET}"
        assert _SECRET.encode() not in request.content
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({"query": "checkpoint replay", "max_results": 1}),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )

    llm = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.INFO, logger="axiom.providers"):
        result = llm.complete_structured(
            WebSearchInput,
            [{"role": "user", "content": "checkpoint replay"}],
        )
    assert isinstance(result, WebSearchInput)
    assert result.query == "checkpoint replay"
    assert _SECRET not in caplog.text
    assert "Bearer" not in caplog.text
    assert '"provider": "openai"' in caplog.text
    assert '"model": "gpt-4o-mini"' in caplog.text
    assert '"status": 200' in caplog.text
    assert '"prompt_tokens": 11' in caplog.text
    assert '"completion_tokens": 7' in caplog.text


def test_non_schema_payload_is_returned_for_the_existing_repair() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json={"choices": [{"message": {"content": "{not-json"}}]})

    result = LiveLlm(_settings(), transport=httpx.MockTransport(handler)).complete_structured(
        WebSearchInput,
        [{"role": "user", "content": "checkpoint replay"}],
    )
    assert result == "{not-json"


def test_schema_mismatch_returns_the_raw_json() -> None:
    raw = json.dumps({"query": "", "max_results": 1})

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json={"choices": [{"message": {"content": raw}}]})

    result = LiveLlm(_settings(), transport=httpx.MockTransport(handler)).complete_structured(
        WebSearchInput,
        [{"role": "user", "content": "checkpoint replay"}],
    )
    assert result == raw


def test_error_body_redacts_the_key_and_authorization(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(500, text=f"upstream saw {_SECRET} Authorization: Bearer {_SECRET}")

    llm = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.INFO, logger="axiom.providers"):
        with pytest.raises(ProviderCallError) as caught:
            llm.complete_structured(WebSearchInput, [{"role": "user", "content": "checkpoint"}])
    assert _SECRET not in str(caught.value)
    assert _SECRET not in caplog.text
    assert "Bearer" not in str(caught.value)
    assert "[redacted]" in str(caught.value)
    assert '"status": 500' in caplog.text


def test_tavily_hits_are_real_and_not_simulated(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {_SEARCH_SECRET}"
        assert _SEARCH_SECRET.encode() not in request.content
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Checkpoint notes",
                        "url": "https://example.org/notes",
                        "content": "A real passage",
                    }
                ]
            },
        )

    search = LiveSearch(_settings(), transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.INFO, logger="axiom.providers"):
        hits = search.search("checkpoint replay", 3)
    assert len(hits) == 1
    assert hits[0].title == "Checkpoint notes"
    assert hits[0].snippet == "A real passage"
    assert hits[0].domain == "example.org"
    assert hits[0].provider.name == "tavily"
    assert hits[0].provider.simulated is False
    assert _SEARCH_SECRET not in caplog.text
    assert '"provider": "tavily"' in caplog.text
    assert '"prompt_tokens": null' in caplog.text


def test_other_vendors_are_rejected_before_a_socket() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"socket opened for {request.url}")

    llm = LiveLlm(_settings(LLM_PROVIDER="anthropic"), transport=httpx.MockTransport(refuse))
    with pytest.raises(UnsupportedProvider):
        llm.complete_structured(WebSearchInput, [{"role": "user", "content": "checkpoint"}])
    search = LiveSearch(_settings(SEARCH_PROVIDER="brave"), transport=httpx.MockTransport(refuse))
    with pytest.raises(UnsupportedProvider):
        search.search("checkpoint", 1)


def test_live_mode_selects_the_interface_and_demo_mode_stays_on_fixtures() -> None:
    selected = get_provider(_settings())
    assert isinstance(selected, LiveResearchProvider)
    assert isinstance(get_provider(load_settings({})), DemoProvider)


class _Ping(BaseModel):
    model_config = ConfigDict(extra="ignore")

    answer: str


@pytest.mark.skipif(not _live_ready(), reason="AXIOM_LIVE_SMOKE is unset or a key is missing")
def test_live_smoke_search_and_structured_completion(caplog: pytest.LogCaptureFixture) -> None:
    settings = load_settings()
    updates: dict[str, str] = {}
    if not settings.llm_provider:
        updates["llm_provider"] = "openai"
    if not settings.search_provider:
        updates["search_provider"] = "tavily"
    if not settings.llm_model:
        updates["llm_model"] = "gpt-4o-mini"
    current = settings.model_copy(update=updates) if updates else settings
    secrets = (
        current.llm_api_key.get_secret_value(),
        current.search_api_key.get_secret_value(),
    )
    with caplog.at_level(logging.INFO, logger="axiom.providers"):
        parsed = LiveLlm(current).complete_structured(
            _Ping,
            [{"role": "user", "content": "Reply with json whose answer is pong."}],
        )
        hits = LiveSearch(current).search("postgres wal checkpoint", 1)
    assert isinstance(parsed, _Ping)
    assert parsed.answer
    assert hits
    assert hits[0].provider.simulated is False
    assert hits[0].url.startswith("http")
    for secret in secrets:
        assert secret not in caplog.text
