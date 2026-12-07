import json

import pytest

from app.agents.providers import DemoProviderNotSelected, get_provider
from app.agents.providers.demo import CORPUS, DemoProvider
from app.core.config import load_settings
from app.domain.graph_validation import validate_plan
from app.domain.schemas import Plan, WebSearchInput


def test_search_checkpoint_replay_is_stable_and_simulated() -> None:
    provider = DemoProvider()
    first = provider.search("checkpoint replay", 3)
    second = provider.search("checkpoint replay", 3)
    assert [hit.model_dump() for hit in first] == [hit.model_dump() for hit in second]
    assert len(first) == 3
    assert all(hit.provider.simulated is True for hit in first)
    assert all(hit.provider.name == "demo" for hit in first)
    assert all(hit.domain == "example.org" for hit in first)


def test_primary_sources_exclude_open_web() -> None:
    hits = DemoProvider().search("checkpoint replay", 3, sources="primary")
    assert hits
    assert all(hit.source_class == "primary" for hit in hits)
    assert not any(hit.source_class == "open-web" for hit in hits)


def test_same_question_and_depth_keep_the_same_task_ids() -> None:
    provider = DemoProvider()
    messages = [
        {
            "role": "user",
            "content": "How does checkpoint replay work after a worker dies?",
            "depth": "survey",
            "task_id": "plan",
        }
    ]
    first = provider.complete_structured(Plan, messages)
    second = provider.complete_structured(Plan, messages)
    assert isinstance(first, Plan)
    assert isinstance(second, Plan)
    assert [task.id for task in first.tasks] == [task.id for task in second.tasks]
    validate_plan(first, "survey")
    assert first.model_dump() == second.model_dump()


def test_page_text_is_stable() -> None:
    provider = DemoProvider()
    url = provider.search("checkpoint replay", 1)[0].url
    assert provider.page_text(url) == provider.page_text(url)
    assert len(CORPUS) >= 8


def test_structured_output_matches_the_schema() -> None:
    result = DemoProvider().complete_structured(
        WebSearchInput,
        [{"role": "user", "content": "checkpoint replay", "task_id": "research-1"}],
    )
    assert isinstance(result, WebSearchInput)
    assert result.query
    assert 1 <= result.max_results <= 5


def test_malformed_json_hook_is_off_unless_named() -> None:
    provider = DemoProvider()
    messages = [{"role": "user", "content": "checkpoint replay", "depth": "survey"}]
    valid = provider.complete_structured(Plan, messages)
    assert isinstance(valid, Plan)
    broken = provider.complete_structured(Plan, messages, fault="malformed_json")
    assert isinstance(broken, str)
    with pytest.raises(json.JSONDecodeError):
        json.loads(broken)


def test_demo_provider_is_not_selected_when_demo_mode_is_off() -> None:
    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": "present",
            "SEARCH_API_KEY": "present",
        }
    )
    assert settings.demo_mode is False
    with pytest.raises(DemoProviderNotSelected):
        get_provider(settings)
    assert isinstance(get_provider(load_settings({})), DemoProvider)
