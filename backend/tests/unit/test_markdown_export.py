"""Unit tests for resolved Markdown export and filename helpers."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.presenters.frontend import export_report_filename, render_export_markdown


def _source(
    *,
    source_id: uuid.UUID,
    title: str,
    url: str,
    domain: str,
    publisher: str,
    offset_seconds: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=source_id,
        title=title,
        url=url,
        domain=domain,
        publisher=publisher,
        retrieved_at=datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
        + timedelta(seconds=offset_seconds),
        excerpt="Excerpt.",
    )


def test_render_export_markdown_resolves_tokens_and_appends_numbered_references() -> None:
    s1_id = uuid.UUID("11111111-1111-4111-8111-111111111111")
    s2_id = uuid.UUID("22222222-2222-4222-8222-222222222222")
    s1 = _source(
        source_id=s1_id,
        title="Postgres [WAL] Internals",
        url="https://docs.postgresql.org/wal(v16)?token=secret123",
        domain="docs.postgresql.org",
        publisher="PostgreSQL Global Development Group",
        offset_seconds=0,
    )
    s2 = _source(
        source_id=s2_id,
        title="Crash Recovery Notes",
        url="https://example.org/crash recovery",
        domain="example.org",
        publisher="example.org",
        offset_seconds=10,
    )
    report = SimpleNamespace(
        markdown=(
            "# WAL Replay\n\n"
            "## Executive summary\n\n"
            f"Postgres replays redo records {{{{{s1_id}}}}} and validates checkpoints {{{{{s2_id}}}}}.\n\n"
            "## Sources\n\n"
            f"- Postgres [WAL] Internals {{{{{s1_id}}}}}\n"
            f"- Crash Recovery Notes {{{{{s2_id}}}}}\n"
        ),
        citation_map={str(s1_id): s1.url, str(s2_id): s2.url},
    )

    exported = render_export_markdown(report, [s2, s1])

    assert f"{{{{{s1_id}}}}}" not in exported
    assert f"{{{{{s2_id}}}}}" not in exported
    assert "secret123" not in exported
    assert "[1](https://docs.postgresql.org/wal%28v16%29?token=" in exported
    assert "[redacted]" in exported
    assert "[2](https://example.org/crash%20recovery)" in exported
    assert "## References" in exported
    assert "1. [Postgres \\[WAL\\] Internals](https://docs.postgresql.org/wal%28v16%29?token=" in exported
    assert "PostgreSQL Global Development Group (`docs.postgresql.org`)" in exported
    assert "2. [Crash Recovery Notes](https://example.org/crash%20recovery) — example.org" in exported
    # Internal stored markdown was never mutated.
    assert f"{{{{{s1_id}}}}}" in report.markdown


def test_render_export_markdown_uses_citation_map_fallback_and_handles_no_sources() -> None:
    orphan_id = "orphan-src-9"
    report_with_fallback = SimpleNamespace(
        markdown=f"# Report\n\nFallback citation {{{{{orphan_id}}}}}.\n",
        citation_map={orphan_id: "https://fallback.example/paper"},
    )
    exported = render_export_markdown(report_with_fallback, [])
    assert f"{{{{{orphan_id}}}}}" not in exported
    assert "[1](https://fallback.example/paper)" in exported
    assert "## References" in exported
    assert "1. [https://fallback.example/paper](https://fallback.example/paper)" in exported

    empty_report = SimpleNamespace(markdown="# Empty\n\nNo citations.\n", citation_map={})
    empty_exported = render_export_markdown(empty_report, [])
    assert empty_exported == "# Empty\n\nNo citations.\n"
    assert "## References" not in empty_exported


def test_export_report_filename_sanitizes_titles() -> None:
    assert export_report_filename("How does Postgres replay WAL?") == "axiom-how-does-postgres-replay-wal.md"
    assert export_report_filename("!!!") == "axiom-shared-report.md"
