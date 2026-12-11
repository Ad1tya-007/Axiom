"""Local span log, plus OTLP when the exporter endpoint is set."""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import redact, setup_logging
from app.domain.budgets import classify_error

_LOGGER = logging.getLogger("axiom.trace")


@contextmanager
def span(name: str, **fields: Any) -> Iterator[None]:
    started = time.perf_counter()
    try:
        yield
    except BaseException as exc:
        _finish(name, started, "error", classify_error(exc).value, fields)
        raise
    else:
        _finish(name, started, "ok", None, fields)


def emit(name: str, **fields: Any) -> None:
    status = str(fields.pop("status", "ok"))
    error_class = fields.pop("error_class", None)
    _finish(name, time.perf_counter(), status, error_class, fields)


def read_spans(run_id: str, directory: Path | None = None) -> list[dict[str, Any]]:
    path = _path(run_id, directory)
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    rows.sort(key=lambda row: str(row.get("timestamp") or ""))
    return rows


def _finish(
    name: str,
    started: float,
    status: str,
    error_class: str | None,
    fields: dict[str, Any],
) -> None:
    duration_ms = max(0, int((time.perf_counter() - started) * 1000))
    record = redact(
        {
            "name": name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "duration_ms": duration_ms,
            "status": status,
            "error_class": error_class,
            "trace_id": fields.get("trace_id") or uuid.uuid4().hex,
            **fields,
        }
    )
    if not isinstance(record, dict):
        return
    setup_logging()
    _LOGGER.info(name, extra={"fields": record})
    run_id = record.get("run_id")
    if isinstance(run_id, str) and run_id:
        _append(run_id, record)
    _export(record)


def _append(run_id: str, record: dict[str, Any]) -> None:
    path = _path(run_id, None)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, default=str) + "\n")
    except OSError as exc:
        _LOGGER.warning("Unable to write trace file %s: %s", path, exc)


def _path(run_id: str, directory: Path | None) -> Path:
    if directory is not None:
        root = directory
    else:
        configured = os.environ.get("AXIOM_TRACES_DIR", "").strip()
        root = Path(configured) if configured else Path.cwd() / "traces"
    return root / f"{run_id}.jsonl"


def _export(record: dict[str, Any]) -> None:
    endpoint = get_settings().otel_exporter_otlp_endpoint.strip()
    if not endpoint:
        return
    url = endpoint.rstrip("/") + "/v1/traces"
    try:
        httpx.post(url, json={"resourceSpans": [{"scopeSpans": [{"spans": [record]}]}]}, timeout=1.0)
    except httpx.HTTPError:
        return
