"""Provider contract for structured completions and search."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict


class ProviderMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["demo", "openai", "tavily"] = "demo"
    simulated: bool = True


class SearchHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: str
    snippet: str
    domain: str
    source_class: Literal["open-web", "primary"]
    provider: ProviderMeta


class ResearchProvider(Protocol):
    def complete_structured(
        self,
        schema: type[BaseModel],
        messages: Sequence[Mapping[str, object]],
        *,
        fault: str | None = None,
    ) -> BaseModel | str:
        """Return a schema instance, or malformed JSON when a test fault is set."""

    def search(
        self,
        query: str,
        max_results: int,
        *,
        sources: str = "mixed",
        search_depth: str = "basic",
    ) -> list[SearchHit]:
        """Return fixture hits. No network call."""
