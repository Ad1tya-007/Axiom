"""JSON logs. Sensitive keys are hashed before a line is written."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_SENSITIVE = ("api_key", "apikey", "authorization", "token", "secret", "password", "ticket")
_SENSITIVE_EXACT = frozenset({"code", "state", "code_verifier"})
_SENSITIVE_QUERY_KEYS = (
    "api_key",
    "apikey",
    "authorization",
    "token",
    "secret",
    "password",
    "key",
    "auth",
    "ticket",
    "code",
    "state",
    "reset_token",
)
_HEADER = re.compile(r"(?i)authorization\s*[:=]\s*\S+(?:\s+\S+)?")
_BEARER = re.compile(r"(?i)bearer\s+\S+")
_OPENAI_KEY = re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}\b")
_STRIPE_KEY = re.compile(r"\b(?:sk|rk)_(?:test|live)_[A-Za-z0-9]{10,}\b")
_STRIPE_WEBHOOK_SECRET = re.compile(r"\bwhsec_[A-Za-z0-9]{10,}\b")
_QUERY_SECRET = re.compile(
    r"(?i)([?&](?:code|state|ticket|reset[_-]?token|token)=)([^\s&#,;'\")\}\]]+)"
)
_KEY_ASSIGN = re.compile(
    r"(?i)\b(api[_-]?key|apikey|access[_-]?token|auth[_-]?token|reset[_-]?token|secret|password|token|ticket|code[_-]?verifier)\s*([:=])\s*([^\s&,;'\")\}\]]+)"
)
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
    return folded in _SENSITIVE_EXACT or any(part in folded for part in _SENSITIVE)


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


def scrub_secrets(text: str) -> str:
    """Scrub bearer tokens, API keys, authorization headers, and secret assignments."""

    cleaned = _HEADER.sub("authorization=[redacted]", text)
    cleaned = _BEARER.sub("bearer [redacted]", cleaned)
    cleaned = _OPENAI_KEY.sub("[redacted]", cleaned)
    cleaned = _STRIPE_KEY.sub("[redacted]", cleaned)
    cleaned = _STRIPE_WEBHOOK_SECRET.sub("[redacted]", cleaned)
    cleaned = _QUERY_SECRET.sub(r"\1[redacted]", cleaned)
    cleaned = _KEY_ASSIGN.sub(r"\1\2[redacted]", cleaned)
    return cleaned


def sanitize_url(url: str) -> str:
    """Remove URL userinfo credentials and sensitive query parameter values."""

    raw = url.strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return scrub_secrets(raw)
    if not parsed.scheme or not parsed.netloc:
        return scrub_secrets(raw)
    netloc = parsed.netloc
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[1]
    query = parsed.query
    if query:
        pairs = parse_qsl(query, keep_blank_values=True)
        cleaned_pairs: list[tuple[str, str]] = []
        changed = False
        for key, value in pairs:
            folded = key.lower().replace("-", "_")
            if any(part in folded for part in _SENSITIVE_QUERY_KEYS):
                cleaned_pairs.append((key, "[redacted]"))
                changed = True
            else:
                scrubbed_val = scrub_secrets(value)
                if scrubbed_val != value:
                    changed = True
                cleaned_pairs.append((key, scrubbed_val))
        if changed:
            query = urlencode(cleaned_pairs)
    rebuilt = urlunsplit((parsed.scheme, netloc, parsed.path, query, parsed.fragment))
    return scrub_secrets(rebuilt)


def sanitize_error_message(message: str, *, max_length: int = 400) -> str:
    """Return a bounded, secret-free error message."""

    cleaned = " ".join(scrub_secrets(message).split()).strip()
    if len(cleaned) > max_length:
        return cleaned[: max(1, max_length - 3)].rstrip() + "..."
    return cleaned


def sanitize_mapping(value: Any) -> Any:
    """Recursively scrub secrets and drop sensitive keys from structured JSON data."""

    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if sensitive_key(key_str):
                cleaned[key_str] = "[redacted]"
            else:
                cleaned[key_str] = sanitize_mapping(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize_mapping(item) for item in value]
    if isinstance(value, str):
        return scrub_secrets(value)
    return value


def _hash(value: Any) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


def _scrub(text: str) -> str:
    return scrub_secrets(text)
