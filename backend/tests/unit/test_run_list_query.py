"""Unit tests for GET /api/runs search filter normalization."""

from __future__ import annotations

import pytest

from app.domain.run_list_query import (
    InvalidRunListFilter,
    backend_statuses_for_filter,
    escape_like_pattern,
    normalize_run_list_model,
    normalize_run_list_query,
)


def test_normalize_run_list_query_trims_and_rejects_overlong_values() -> None:
    assert normalize_run_list_query(None) is None
    assert normalize_run_list_query("   ") is None
    assert normalize_run_list_query("  wal replay  ") == "wal replay"
    with pytest.raises(InvalidRunListFilter, match="at most 200"):
        normalize_run_list_query("x" * 201)


def test_backend_statuses_for_filter_maps_frontend_and_backend_names() -> None:
    assert backend_statuses_for_filter(None) is None
    assert backend_statuses_for_filter("all") is None
    assert backend_statuses_for_filter("queued") == ("CREATED", "PLANNING")
    assert backend_statuses_for_filter("running") == ("RUNNING", "SYNTHESIZING")
    assert backend_statuses_for_filter("awaiting_review") == (
        "WAITING_PLAN_APPROVAL",
        "WAITING_APPROVAL",
    )
    assert backend_statuses_for_filter("FAILED") == ("FAILED",)
    with pytest.raises(InvalidRunListFilter, match="Unsupported status"):
        backend_statuses_for_filter("archived")


def test_normalize_run_list_model_accepts_supported_models_only() -> None:
    assert normalize_run_list_model(None) is None
    assert normalize_run_list_model("all") is None
    assert normalize_run_list_model(" gpt-4.1 ") == "gpt-4.1"
    with pytest.raises(InvalidRunListFilter, match="Unsupported model"):
        normalize_run_list_model("gpt-3.5")


def test_escape_like_pattern_escapes_wildcards() -> None:
    assert escape_like_pattern(r"100%_done\now") == r"100\%\_done\\now"
