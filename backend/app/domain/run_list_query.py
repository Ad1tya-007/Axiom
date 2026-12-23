"""Normalize GET /api/runs search filters."""

from __future__ import annotations

from app.domain.schemas import SUPPORTED_MODELS
from app.domain.state_machine import RunStatus, frontend_status

MAX_RUN_LIST_QUERY_LENGTH = 200

FRONTEND_RUN_STATUSES: frozenset[str] = frozenset(
    {
        "queued",
        "running",
        "paused",
        "awaiting_review",
        "completed",
        "failed",
        "cancelled",
    }
)

_BACKEND_STATUSES: frozenset[str] = frozenset(status.value for status in RunStatus)

_FRONTEND_TO_BACKEND: dict[str, tuple[str, ...]] = {}
for _status in RunStatus:
    _label = frontend_status(_status).status
    _FRONTEND_TO_BACKEND[_label] = (*_FRONTEND_TO_BACKEND.get(_label, ()), _status.value)


class InvalidRunListFilter(ValueError):
    """A list query parameter is present but not usable."""


def normalize_run_list_query(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_RUN_LIST_QUERY_LENGTH:
        raise InvalidRunListFilter(
            f"q must be at most {MAX_RUN_LIST_QUERY_LENGTH} characters."
        )
    return cleaned


def backend_statuses_for_filter(value: str | None) -> tuple[str, ...] | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned == "all":
        return None
    if cleaned in FRONTEND_RUN_STATUSES:
        return _FRONTEND_TO_BACKEND[cleaned]
    upper = cleaned.upper()
    if upper in _BACKEND_STATUSES:
        return (upper,)
    raise InvalidRunListFilter(f"Unsupported status filter {value!r}.")


def normalize_run_list_model(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned == "all":
        return None
    if cleaned not in SUPPORTED_MODELS:
        raise InvalidRunListFilter(f"Unsupported model filter {value!r}.")
    return cleaned


def escape_like_pattern(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
