"""Unit tests for LiveSearch sources modes, Tavily search_depth, and URL deduplication."""

from __future__ import annotations

import json

import httpx

from app.agents.providers.live_search import (
    NON_PRIMARY_EXCLUDE_DOMAINS,
    PRIMARY_INCLUDE_DOMAINS,
    LiveSearch,
    classify_source_domain,
)
from app.core.config import Settings, load_settings


def _settings() -> Settings:
    return load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": "sk-test-key",
            "SEARCH_API_KEY": "tvly-test-key",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )


def test_classify_source_domain_distinguishes_primary_and_open_web() -> None:
    assert classify_source_domain("arxiv.org") == "primary"
    assert classify_source_domain("www.postgresql.org") == "primary"
    assert classify_source_domain("cs.stanford.edu") == "primary"
    assert classify_source_domain("nvd.nist.gov") == "primary"
    assert classify_source_domain("docs.python.org") == "primary"
    assert classify_source_domain("blog.example.com") == "open-web"
    assert classify_source_domain("reddit.com") == "open-web"


def test_primary_sources_mode_sets_primary_include_and_excludes_social() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Community post",
                        "url": "https://blog.example.com/wal",
                        "content": "Secondary summary",
                    },
                    {
                        "title": "PostgreSQL WAL Docs",
                        "url": "https://www.postgresql.org/docs/current/wal.html",
                        "content": "Official WAL documentation",
                    },
                    {
                        "title": "arXiv Paper",
                        "url": "https://arxiv.org/abs/2501.00001",
                        "content": "Primary paper",
                    },
                ]
            },
        )

    search = LiveSearch(_settings(), transport=httpx.MockTransport(handler))
    hits = search.search("postgres wal", 2, sources="primary", search_depth="advanced")

    assert len(captured) == 1
    payload = captured[0]
    assert payload["search_depth"] == "advanced"
    assert payload["include_domains"] == list(PRIMARY_INCLUDE_DOMAINS)
    assert payload["exclude_domains"] == list(NON_PRIMARY_EXCLUDE_DOMAINS)
    assert len(hits) == 2
    assert all(hit.source_class == "primary" for hit in hits)
    assert hits[0].domain == "www.postgresql.org"
    assert hits[1].domain == "arxiv.org"


def test_mixed_sources_mode_balances_primary_and_open_web_and_deduplicates() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Primary 1",
                        "url": "https://arxiv.org/abs/1",
                        "content": "Paper 1",
                    },
                    {
                        "title": "Primary 1 duplicate trailing slash",
                        "url": "https://arxiv.org/abs/1/",
                        "content": "Duplicate",
                    },
                    {
                        "title": "Primary 2",
                        "url": "https://www.postgresql.org/docs/wal",
                        "content": "Docs",
                    },
                    {
                        "title": "Open web 1",
                        "url": "https://engineering.example.com/wal",
                        "content": "Engineering post",
                    },
                    {
                        "title": "Open web 2",
                        "url": "https://news.example.com/wal",
                        "content": "News post",
                    },
                ]
            },
        )

    search = LiveSearch(_settings(), transport=httpx.MockTransport(handler))
    hits = search.search("postgres wal", 4, sources="mixed", search_depth="basic")

    payload = captured[0]
    assert payload["search_depth"] == "basic"
    assert "include_domains" not in payload
    assert "exclude_domains" not in payload
    assert len(hits) == 4
    # Interleaved primary, open-web, primary, open-web
    assert [hit.source_class for hit in hits] == ["primary", "open-web", "primary", "open-web"]
    assert len({hit.url.rstrip("/") for hit in hits}) == 4


def test_open_web_mode_uses_broad_search_and_honors_run_domain_guardrails() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Open post",
                        "url": "https://news.ycombinator.com/item?id=1",
                        "content": "Discussion",
                    },
                    {
                        "title": "Docs",
                        "url": "https://www.postgresql.org/docs/wal",
                        "content": "Official docs",
                    },
                ]
            },
        )

    search = LiveSearch(_settings(), transport=httpx.MockTransport(handler))
    hits = search.search(
        "postgres wal",
        2,
        sources="open-web",
        search_depth="basic",
        allowed_domains=["news.ycombinator.com", "postgresql.org"],
        blocked_domains=["reddit.com"],
    )

    payload = captured[0]
    assert payload["search_depth"] == "basic"
    assert payload["include_domains"] == ["news.ycombinator.com", "postgresql.org"]
    assert payload["exclude_domains"] == ["reddit.com"]
    # Open-web preserves broad Tavily ordering rather than forcing primary first.
    assert [hit.domain for hit in hits] == ["news.ycombinator.com", "www.postgresql.org"]
