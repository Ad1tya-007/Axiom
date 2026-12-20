"""Tests for production deployment configuration: DB URLs, CORS, and tracing."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import (
    DEFAULT_CORS_ORIGINS,
    load_settings,
    normalize_asyncpg_url,
    normalize_psycopg_url,
    parse_cors_origins,
)
from app.core.cors import install_cors
from app.observability import tracing
from app.orchestration.checkpointing import psycopg_url


def test_normalize_asyncpg_url_schemes_and_local_defaults() -> None:
    local = "postgresql+asyncpg://axiom:axiom@localhost:5432/axiom"
    assert normalize_asyncpg_url(local) == (local, {})

    compose = "postgresql+asyncpg://axiom:axiom@postgres:5432/axiom"
    assert normalize_asyncpg_url(compose) == (compose, {})

    railway_internal = "postgresql://postgres:secret@postgres.railway.internal:5432/railway"
    assert normalize_asyncpg_url(railway_internal) == (
        "postgresql+asyncpg://postgres:secret@postgres.railway.internal:5432/railway",
        {},
    )

    legacy = "postgres://user:p%40ss@db.example.com:5432/axiom"
    assert normalize_asyncpg_url(legacy) == (
        "postgresql+asyncpg://user:p%40ss@db.example.com:5432/axiom",
        {},
    )


def test_normalize_asyncpg_url_translates_sslmode_and_strips_channel_binding() -> None:
    neon = "postgresql://user:pass@ep-demo.neon.tech/neondb?sslmode=require&channel_binding=require"
    url, connect_args = normalize_asyncpg_url(neon)
    assert url == "postgresql+asyncpg://user:pass@ep-demo.neon.tech/neondb"
    assert connect_args == {"ssl": "require"}

    verify_full = "postgres://user:pass@host:5432/db?sslmode=verify-full&application_name=axiom"
    url, connect_args = normalize_asyncpg_url(verify_full)
    assert url == "postgresql+asyncpg://user:pass@host:5432/db?application_name=axiom"
    assert connect_args == {"ssl": "verify-full"}

    disabled = "postgresql://user:pass@host:5432/db?sslmode=disable"
    url, connect_args = normalize_asyncpg_url(disabled)
    assert url == "postgresql+asyncpg://user:pass@host:5432/db"
    assert connect_args == {"ssl": "disable"}

    explicit_ssl = "postgresql+asyncpg://user:pass@host:5432/db?ssl=require"
    url, connect_args = normalize_asyncpg_url(explicit_ssl)
    assert url == "postgresql+asyncpg://user:pass@host:5432/db?ssl=require"
    assert connect_args == {}


def test_psycopg_url_normalization_preserves_sslmode_and_converts_ssl() -> None:
    assert (
        normalize_psycopg_url("postgresql+asyncpg://axiom:axiom@localhost:5432/axiom")
        == "postgresql://axiom:axiom@localhost:5432/axiom"
    )
    assert (
        normalize_psycopg_url("postgres://user:pass@host:5432/db?sslmode=require&channel_binding=require")
        == "postgresql://user:pass@host:5432/db?sslmode=require&channel_binding=require"
    )
    assert (
        normalize_psycopg_url("postgresql+asyncpg://user:pass@host:5432/db?ssl=require")
        == "postgresql://user:pass@host:5432/db?sslmode=require"
    )
    assert (
        psycopg_url("postgres://user:pass@host:5432/db?sslmode=require")
        == "postgresql://user:pass@host:5432/db?sslmode=require"
    )


def test_settings_exposes_both_asyncpg_and_psycopg_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = "postgres://user:pass@db.example.com:5432/axiom?sslmode=require&channel_binding=require"
    settings = load_settings({"DATABASE_URL": raw})
    assert settings.database_url == "postgresql+asyncpg://user:pass@db.example.com:5432/axiom"
    assert settings.database_connect_args == {"ssl": "require"}
    assert settings.psycopg_database_url == (
        "postgresql://user:pass@db.example.com:5432/axiom?sslmode=require&channel_binding=require"
    )

    monkeypatch.setenv("DATABASE_URL", raw)
    assert psycopg_url() == (
        "postgresql://user:pass@db.example.com:5432/axiom?sslmode=require&channel_binding=require"
    )


def test_parse_cors_origins_defaults_and_cleaning() -> None:
    assert parse_cors_origins("") == DEFAULT_CORS_ORIGINS
    assert parse_cors_origins("  , , ") == DEFAULT_CORS_ORIGINS
    assert parse_cors_origins(
        " https://use-axiom.vercel.app/ , http://localhost:3000/ , https://use-axiom.vercel.app "
    ) == ("https://use-axiom.vercel.app", "http://localhost:3000")


def test_install_cors_honors_configured_origins_and_regex() -> None:
    settings = load_settings(
        {
            "CORS_ORIGINS": "https://use-axiom.vercel.app/, http://localhost:3000",
            "CORS_ORIGIN_REGEX": r"https://use-axiom-[a-z0-9-]+\.vercel\.app",
        }
    )
    test_app = FastAPI()
    install_cors(test_app, settings=settings)

    @test_app.get("/ping")
    def _ping() -> dict[str, str]:
        return {"ok": "true"}

    client = TestClient(test_app)

    prod = client.get("/ping", headers={"Origin": "https://use-axiom.vercel.app"})
    assert prod.headers.get("access-control-allow-origin") == "https://use-axiom.vercel.app"
    assert prod.headers.get("access-control-allow-credentials") == "true"

    preview = client.get("/ping", headers={"Origin": "https://use-axiom-pr-46.vercel.app"})
    assert preview.headers.get("access-control-allow-origin") == "https://use-axiom-pr-46.vercel.app"
    assert preview.headers.get("access-control-allow-credentials") == "true"

    blocked = client.get("/ping", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in blocked.headers


def test_tracing_uses_configured_traces_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    traces_dir = tmp_path / "custom-traces"
    monkeypatch.setenv("AXIOM_TRACES_DIR", str(traces_dir))
    tracing.emit("unit.test", run_id="run-123")
    spans = tracing.read_spans("run-123")
    assert len(spans) == 1
    assert spans[0]["name"] == "unit.test"
    assert (traces_dir / "run-123.jsonl").exists()


def test_tracing_handles_unwritable_path_without_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setenv("AXIOM_TRACES_DIR", str(blocker / "nested"))

    with caplog.at_level("WARNING", logger="axiom.trace"):
        tracing.emit("unit.unwritable", run_id="run-456")

    assert any("Unable to write trace file" in record.message for record in caplog.records)
