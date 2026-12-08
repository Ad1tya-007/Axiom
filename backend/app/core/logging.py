"""JSON logs. Sensitive keys are hashed before a line is written."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from typing import Any

_SENSITIVE = ("api_key", "authorization", "token", "secret")
_HEADER = re.compile(r"(?i)authorization\s*[:=]\s*\S+(?:\s+\S+)?")
_BEARER = re.compile(r"(?i)bearer\s+\S+")
_FIELDS = (
    "run_id",
    "task_id",
    "attempt_id",
    "trace_id",
    "provider",
    "model",
    "duration_ms",
    "status",
    "error_class",
    "name",
)


def sensitive_key(key: str) -> bool:
    folded = key.lower().replace("-", "_")
    return any(part in folded for part in _SENSITIVE)


def redact(value: Any) -> Any:
    """Hash values whose key matches a secret. Other values pass through."""

    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if sensitive_key(str(key)):
                cleaned[str(key)] = _hash(item)
            else:
                cleaned[str(key)] = redact(item)
        return cleaned
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _scrub(value)
    return value


def render_log(record: logging.LogRecord) -> str:
    payload: dict[str, Any] = {
        "level": record.levelname,
        "message": _scrub(record.getMessage()),
    }
    for name in _FIELDS:
        if hasattr(record, name):
            payload[name] = getattr(record, name)
    extra = getattr(record, "fields", None)
    if isinstance(extra, dict):
        payload.update(extra)
    return json.dumps(redact(payload), sort_keys=True, default=str)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return render_log(record)


def setup_logging() -> None:
    logger = logging.getLogger("axiom")
    if logger.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _hash(value: Any) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


def _scrub(text: str) -> str:
    text = _HEADER.sub("authorization=[redacted]", text)
    return _BEARER.sub("bearer [redacted]", text)
