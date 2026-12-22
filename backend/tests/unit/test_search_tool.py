import pytest
from pydantic import ValidationError

from app.agents.providers.base import ProviderMeta, SearchHit
from app.agents.providers.demo import DemoProvider
from app.tools.search import web_search


class _CountingProvider:
    def __init__(self, hits: list[SearchHit] | None = None) -> None:
        self.calls = 0
        self.hits = hits or []
        self.last_kwargs: dict[str, object] = {}

    def search(self, query: str, max_results: int, **kwargs: object) -> list[SearchHit]:
        self.calls += 1
        self.last_kwargs = dict(kwargs)
        return self.hits


def _hit(snippet: str, *, simulated: bool = False) -> SearchHit:
    return SearchHit(
        title="Notes",
        url="https://example.org/notes",
        snippet=snippet,
        domain="example.org",
        source_class="primary",
        provider=ProviderMeta(simulated=simulated),
    )


def test_empty_query_fails_before_the_provider_is_called() -> None:
    provider = _CountingProvider()
    with pytest.raises(ValidationError):
        web_search({"query": "", "max_results": 3}, provider=provider)
    assert provider.calls == 0


def test_max_results_three_returns_exactly_three() -> None:
    hits = web_search({"query": "checkpoint replay", "max_results": 3}, provider=DemoProvider())
    assert len(hits) == 3
    assert all(hit.provider.simulated is True for hit in hits)


def test_long_snippet_is_truncated_and_demo_hits_are_simulated() -> None:
    provider = _CountingProvider([_hit("x" * 600, simulated=False)])
    hits = web_search(
        {"query": "checkpoint replay", "max_results": 1},
        provider=provider,
        demo_mode=True,
    )
    assert provider.calls == 1
    assert len(hits[0].snippet) == 500
    assert hits[0].provider.simulated is True
    assert hits[0].title == "Notes"
    assert hits[0].url == "https://example.org/notes"
    assert hits[0].domain == "example.org"


def test_web_search_forwards_sources_and_search_depth() -> None:
    provider = _CountingProvider([_hit("passage", simulated=False)])
    web_search(
        {
            "query": "checkpoint replay",
            "max_results": 3,
            "sources": "primary",
            "search_depth": "advanced",
        },
        provider=provider,
        demo_mode=False,
    )
    assert provider.last_kwargs["sources"] == "primary"
    assert provider.last_kwargs["search_depth"] == "advanced"
