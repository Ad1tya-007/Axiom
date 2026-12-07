"""Search tool. It validates input before calling a provider."""

from __future__ import annotations

from collections.abc import Mapping

from app.agents.providers import get_provider
from app.agents.providers.base import ResearchProvider, SearchHit
from app.core.config import get_settings
from app.domain.schemas import WebSearchInput

_SNIPPET_LIMIT = 500


def web_search(
    payload: WebSearchInput | Mapping[str, object],
    *,
    provider: ResearchProvider | None = None,
    demo_mode: bool | None = None,
) -> list[SearchHit]:
    """Validate, search, trim snippets, and mark demo hits as simulated."""

    request = payload if isinstance(payload, WebSearchInput) else WebSearchInput.model_validate(payload)
    selected = provider if provider is not None else get_provider()
    hits = list(selected.search(request.query, request.max_results))[: request.max_results]
    simulated = get_settings().demo_mode if demo_mode is None else demo_mode
    trimmed: list[SearchHit] = []
    for hit in hits:
        meta = hit.provider.model_copy(update={"simulated": True}) if simulated else hit.provider
        trimmed.append(
            hit.model_copy(update={"snippet": hit.snippet[:_SNIPPET_LIMIT], "provider": meta})
        )
    return trimmed
