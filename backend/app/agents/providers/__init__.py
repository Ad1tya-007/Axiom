"""Select the demo provider, or the one live vendor pair when demo mode is off."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from app.agents.providers.base import ResearchProvider, SearchHit
from app.agents.providers.demo import DemoProvider
from app.agents.providers.live_llm import LiveLlm, UnsupportedProvider
from app.agents.providers.live_search import LiveSearch
from app.core.config import Settings, get_settings


class DemoProviderNotSelected(Exception):
    """Demo mode is off, so the fixture provider is not used."""


class LiveResearchProvider:
    """Model and search adapters. Callers see the provider interface, not the vendor."""

    def __init__(self, settings: Settings, *, model: str | None = None) -> None:
        self._llm = LiveLlm(settings, model=model)
        self._search = LiveSearch(settings)

    def complete_structured(
        self,
        schema: type[BaseModel],
        messages: Sequence[Mapping[str, object]],
        *,
        fault: str | None = None,
    ) -> BaseModel | str:
        return self._llm.complete_structured(schema, messages, fault=fault)

    def search(
        self,
        query: str,
        max_results: int,
        *,
        sources: str = "mixed",
        search_depth: str = "basic",
        allowed_domains: Sequence[str] | None = None,
        blocked_domains: Sequence[str] | None = None,
    ) -> list[SearchHit]:
        return self._search.search(
            query,
            max_results,
            sources=sources,
            search_depth=search_depth,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )


def get_provider(
    settings: Settings | None = None,
    *,
    model: str | None = None,
) -> ResearchProvider:
    current = settings if settings is not None else get_settings()
    if not current.demo_mode:
        return LiveResearchProvider(current, model=model)
    return DemoProvider()


__all__ = [
    "DemoProvider",
    "DemoProviderNotSelected",
    "LiveResearchProvider",
    "UnsupportedProvider",
    "get_provider",
]
