"""Tavily web search. The only live search vendor."""

from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

import httpx

from app.agents.providers.base import ProviderMeta, SearchHit
from app.agents.providers.live_llm import (
    ProviderCallError,
    UnsupportedProvider,
    log_provider_call,
    redact_text,
)
from app.core.config import Settings

_TAVILY_URL = "https://api.tavily.com/search"
_TIMEOUT = 30.0


class LiveSearch:
    """`SEARCH_PROVIDER=tavily`. Other names raise before any socket opens."""

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport

    def search(
        self,
        query: str,
        max_results: int,
        *,
        sources: str = "mixed",
    ) -> list[SearchHit]:
        """Return real hits. `provider.simulated` is false."""

        del sources
        if self._settings.search_provider != "tavily":
            raise UnsupportedProvider(
                f"SEARCH_PROVIDER must be tavily, not {self._settings.search_provider!r}."
            )
        secret = self._settings.search_api_key.get_secret_value()
        payload = {"query": query, "max_results": max_results, "search_depth": "basic"}
        started = time.perf_counter()
        try:
            response = self._post(payload, secret, started)
            body = response.json()
        except ProviderCallError:
            raise
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            log_provider_call(
                provider="tavily",
                model="",
                status="error",
                duration_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                secrets=(secret,),
            )
            raise ProviderCallError(redact_text(str(exc), (secret,))) from None
        log_provider_call(
            provider="tavily",
            model="",
            status=response.status_code,
            duration_ms=_elapsed(started),
            prompt_tokens=None,
            completion_tokens=None,
            secrets=(secret,),
        )
        return _hits(body, max_results)

    def _post(self, payload: dict[str, object], secret: str, started: float) -> httpx.Response:
        headers = {"Authorization": f"Bearer {secret}"}
        try:
            with httpx.Client(transport=self._transport, timeout=_TIMEOUT) as client:
                response = client.post(_TAVILY_URL, headers=headers, json=payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            detail = redact_text(exc.response.text[:500], (secret,))
            log_provider_call(
                provider="tavily",
                model="",
                status=status,
                duration_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                secrets=(secret,),
            )
            raise ProviderCallError(f"tavily returned {status}: {detail}") from None
        return response


def _hits(body: object, max_results: int) -> list[SearchHit]:
    rows = body.get("results") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        return []
    meta = ProviderMeta(name="tavily", simulated=False)
    hits: list[SearchHit] = []
    for row in rows:
        if len(hits) >= max_results:
            break
        if not isinstance(row, dict):
            continue
        url = row.get("url")
        if not isinstance(url, str) or not url:
            continue
        title = row.get("title") if isinstance(row.get("title"), str) else url
        content = row.get("content") if isinstance(row.get("content"), str) else ""
        host = urlsplit(url).hostname or "unknown"
        hits.append(
            SearchHit(
                title=title,
                url=url,
                snippet=content,
                domain=host,
                source_class="open-web",
                provider=meta,
            )
        )
    return hits


def _elapsed(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
