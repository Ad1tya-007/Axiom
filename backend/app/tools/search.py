"""Search tool. It validates input before calling a provider."""

from __future__ import annotations

import inspect
from collections.abc import Mapping, Sequence

from app.agents.providers import get_provider
from app.agents.providers.base import ResearchProvider, SearchHit
from app.core.config import get_settings
from app.domain.schemas import WebSearchInput

_SNIPPET_LIMIT = 500


def _invoke_provider_search(
    provider: ResearchProvider,
    request: WebSearchInput,
    *,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> list[SearchHit]:
    """Forward optional search parameters only when the selected provider accepts them."""

    search_fn = provider.search
    kwargs: dict[str, object] = {}
    try:
        params = inspect.signature(search_fn).parameters
        has_varkw = any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values())
    except (TypeError, ValueError):
        params = {}
        has_varkw = True

    if has_varkw or "sources" in params:
        kwargs["sources"] = request.sources
    if has_varkw or "search_depth" in params:
        kwargs["search_depth"] = request.search_depth
    if allowed_domains and (has_varkw or "allowed_domains" in params):
        kwargs["allowed_domains"] = allowed_domains
    if blocked_domains and (has_varkw or "blocked_domains" in params):
        kwargs["blocked_domains"] = blocked_domains

    return list(search_fn(request.query, request.max_results, **kwargs))[: request.max_results]


def web_search(
    payload: WebSearchInput | Mapping[str, object],
    *,
    provider: ResearchProvider | None = None,
    demo_mode: bool | None = None,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> list[SearchHit]:
    """Validate, search, trim snippets, and mark demo hits as simulated."""

    request = (
        payload
        if isinstance(payload, WebSearchInput)
        else WebSearchInput.model_validate(payload)
    )
    selected = provider if provider is not None else get_provider()
    hits = _invoke_provider_search(
        selected,
        request,
        allowed_domains=allowed_domains,
        blocked_domains=blocked_domains,
    )
    simulated = get_settings().demo_mode if demo_mode is None else demo_mode
    trimmed: list[SearchHit] = []
    for hit in hits:
        meta = hit.provider.model_copy(update={"simulated": True}) if simulated else hit.provider
        trimmed.append(
            hit.model_copy(update={"snippet": hit.snippet[:_SNIPPET_LIMIT], "provider": meta})
        )
    return trimmed
