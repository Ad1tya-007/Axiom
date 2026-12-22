"""Tavily web search. The only live search vendor."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Literal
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
from app.core.security import normalize_domains

_TAVILY_URL = "https://api.tavily.com/search"
_TIMEOUT = 30.0
_VALID_SOURCES = frozenset({"open-web", "primary", "mixed"})

PRIMARY_INCLUDE_DOMAINS: tuple[str, ...] = (
    "arxiv.org",
    "doi.org",
    "ncbi.nlm.nih.gov",
    "pubmed.ncbi.nlm.nih.gov",
    "nature.com",
    "science.org",
    "ieee.org",
    "acm.org",
    "springer.com",
    "ietf.org",
    "rfc-editor.org",
    "w3.org",
    "nist.gov",
    "europa.eu",
    "who.int",
    "oecd.org",
    "postgresql.org",
    "sqlite.org",
    "python.org",
    "kernel.org",
    "github.com",
    "edu",
    "gov",
    "ac.uk",
    "gov.uk",
)

NON_PRIMARY_EXCLUDE_DOMAINS: tuple[str, ...] = (
    "reddit.com",
    "quora.com",
    "medium.com",
    "substack.com",
    "facebook.com",
    "x.com",
    "twitter.com",
    "tiktok.com",
    "pinterest.com",
    "linkedin.com",
    "fandom.com",
)

_PRIMARY_SUFFIXES: tuple[str, ...] = (
    ".edu",
    ".gov",
    ".mil",
    ".int",
    ".ac.uk",
    ".gov.uk",
)
_PRIMARY_PREFIXES: tuple[str, ...] = (
    "docs.",
    "developer.",
    "developers.",
    "spec.",
    "specs.",
    "rfc.",
    "archive.",
)
_PRIMARY_EXACT_DOMAINS: frozenset[str] = frozenset(
    domain for domain in PRIMARY_INCLUDE_DOMAINS if "." in domain
)


def classify_source_domain(host: str) -> Literal["primary", "open-web"]:
    """Classify a hostname as primary (academic/official/standards) or open-web."""

    folded = host.strip().rstrip(".").lower()
    if not folded:
        return "open-web"
    if any(folded.endswith(suffix) for suffix in _PRIMARY_SUFFIXES):
        return "primary"
    if any(folded.startswith(prefix) for prefix in _PRIMARY_PREFIXES):
        return "primary"
    for domain in _PRIMARY_EXACT_DOMAINS:
        if folded == domain or folded.endswith(f".{domain}"):
            return "primary"
    return "open-web"


def _merge_unique(*groups: Sequence[str] | None) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        if not group:
            continue
        for item in group:
            token = item.strip().lower()
            if token and token not in seen:
                seen.add(token)
                merged.append(token)
    return merged


def _normalize_url_key(url: str) -> str:
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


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
        search_depth: str = "basic",
        allowed_domains: Sequence[str] | None = None,
        blocked_domains: Sequence[str] | None = None,
    ) -> list[SearchHit]:
        """Return real hits honoring `sources` mode and Tavily `search_depth`."""

        if self._settings.search_provider != "tavily":
            raise UnsupportedProvider(
                f"SEARCH_PROVIDER must be tavily, not {self._settings.search_provider!r}."
            )
        mode = sources if sources in _VALID_SOURCES else "mixed"
        tavily_depth = "advanced" if search_depth == "advanced" else "basic"
        effective_allowed = normalize_domains(allowed_domains) if allowed_domains else []
        effective_blocked = normalize_domains(blocked_domains) if blocked_domains else []

        request_max = max(1, int(max_results))
        if mode in {"primary", "mixed"}:
            fetch_limit = min(10, max(request_max, request_max * 2))
        else:
            fetch_limit = min(10, request_max)

        payload: dict[str, object] = {
            "query": query,
            "max_results": fetch_limit,
            "search_depth": tavily_depth,
        }
        if mode == "primary":
            payload["include_domains"] = (
                list(effective_allowed) if effective_allowed else list(PRIMARY_INCLUDE_DOMAINS)
            )
            excluded = _merge_unique(NON_PRIMARY_EXCLUDE_DOMAINS, effective_blocked)
            if excluded:
                payload["exclude_domains"] = excluded
        else:
            if effective_allowed:
                payload["include_domains"] = list(effective_allowed)
            if effective_blocked:
                payload["exclude_domains"] = list(effective_blocked)

        secret = self._settings.search_api_key.get_secret_value()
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
        return _hits(body, request_max, sources=mode)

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


def _hits(body: object, max_results: int, *, sources: str = "mixed") -> list[SearchHit]:
    rows = body.get("results") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        return []
    meta = ProviderMeta(name="tavily", simulated=False)
    candidates: list[SearchHit] = []
    seen_urls: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = row.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        key = _normalize_url_key(url)
        if key in seen_urls:
            continue
        seen_urls.add(key)
        title = row.get("title") if isinstance(row.get("title"), str) else url
        content = row.get("content") if isinstance(row.get("content"), str) else ""
        host = urlsplit(url).hostname or "unknown"
        candidates.append(
            SearchHit(
                title=title,
                url=url,
                snippet=content,
                domain=host,
                source_class=classify_source_domain(host),
                provider=meta,
            )
        )

    if sources == "primary":
        primary = [hit for hit in candidates if hit.source_class == "primary"]
        secondary = [hit for hit in candidates if hit.source_class != "primary"]
        ordered = [*primary, *secondary]
        return ordered[:max_results]

    if sources == "mixed":
        primary = [hit for hit in candidates if hit.source_class == "primary"]
        open_web = [hit for hit in candidates if hit.source_class != "primary"]
        balanced: list[SearchHit] = []
        p_idx = 0
        o_idx = 0
        while len(balanced) < max_results and (p_idx < len(primary) or o_idx < len(open_web)):
            if p_idx < len(primary):
                balanced.append(primary[p_idx])
                p_idx += 1
            if len(balanced) >= max_results:
                break
            if o_idx < len(open_web):
                balanced.append(open_web[o_idx])
                o_idx += 1
        return balanced

    return candidates[:max_results]


def _elapsed(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
