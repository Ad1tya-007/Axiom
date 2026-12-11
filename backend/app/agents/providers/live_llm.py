"""OpenAI structured completions. The only live model vendor."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.evaluation.cost import record_llm_usage

_LOGGER = logging.getLogger("axiom.providers")
_OPENAI_URL = "https://api.openai.com/v1/chat/completions"
_DEFAULT_MODEL = "gpt-4o-mini"
_CONNECT_TIMEOUT = 15.0
_DEFAULT_READ_TIMEOUT = 120.0
_TIMEOUT_ENV = "LLM_TIMEOUT_SECONDS"
_TIMEOUT = httpx.Timeout(_DEFAULT_READ_TIMEOUT, connect=_CONNECT_TIMEOUT)
_GENERIC_TIMEOUT_DETAILS = {
    "timed out",
    "read timed out",
    "the read operation timed out",
    "connect timed out",
    "write timed out",
    "pool timed out",
}


class UnsupportedProvider(Exception):
    """The environment names a vendor this build does not implement."""


class ProviderCallError(Exception):
    """The live call failed. The message has no key material."""


def redact_text(text: str, secrets: Sequence[str]) -> str:
    """Drop key material and Authorization values from a log or error line."""

    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "[redacted]")
    cleaned = re.sub(r"(?i)bearer\s+\S+", "bearer [redacted]", cleaned)
    cleaned = re.sub(
        r"(?i)(authorization['\"]?\s*[:=]\s*)([^,\s}'\"]+)",
        r"\1[redacted]",
        cleaned,
    )
    return cleaned


def log_provider_call(
    *,
    provider: str,
    model: str,
    status: int | str,
    duration_ms: int,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    secrets: Sequence[str],
) -> None:
    """One JSON line: provider, model, status, duration, and token counts."""

    line = json.dumps(
        {
            "event": "provider.call",
            "provider": provider,
            "model": model,
            "status": status,
            "duration_ms": duration_ms,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
        sort_keys=True,
    )
    _LOGGER.info(redact_text(line, secrets))


class LiveLlm:
    """`LLM_PROVIDER=openai`. Other names raise before any socket opens."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        model: str | None = None,
        timeout: httpx.Timeout | float | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._model = model.strip() if isinstance(model, str) and model.strip() else None
        self._timeout = _resolve_timeout(timeout)

    @property
    def timeout(self) -> httpx.Timeout:
        return self._timeout

    def complete_structured(
        self,
        schema: type[BaseModel],
        messages: Sequence[Mapping[str, object]],
        *,
        fault: str | None = None,
    ) -> BaseModel | str | dict[str, Any]:
        """Return a schema instance, or the raw payload when it does not validate."""

        del fault
        if self._settings.llm_provider != "openai":
            raise UnsupportedProvider(
                f"LLM_PROVIDER must be openai, not {self._settings.llm_provider!r}."
            )
        secret = self._settings.llm_api_key.get_secret_value()
        model = self._model or self._settings.llm_model or _DEFAULT_MODEL
        payload = {
            "model": model,
            "messages": _openai_messages(messages, schema),
            "response_format": {"type": "json_object"},
        }
        started = time.perf_counter()
        try:
            response = self._post(payload, secret, started)
            body = response.json()
        except ProviderCallError:
            raise
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            duration_ms = _elapsed(started)
            log_provider_call(
                provider="openai",
                model=model,
                status="error",
                duration_ms=duration_ms,
                prompt_tokens=None,
                completion_tokens=None,
                secrets=(secret,),
            )
            raise ProviderCallError(
                _format_call_error(exc, timeout=self._timeout, secret=secret)
            ) from None
        usage = body.get("usage") if isinstance(body, dict) else None
        prompt_tokens, completion_tokens = _tokens(usage)
        log_provider_call(
            provider="openai",
            model=model,
            status=response.status_code,
            duration_ms=_elapsed(started),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            secrets=(secret,),
        )
        record_llm_usage(model, prompt_tokens, completion_tokens)
        content = _message_content(body)
        return _parse_schema(schema, content)

    def _post(self, payload: dict[str, object], secret: str, started: float) -> httpx.Response:
        headers = {"Authorization": f"Bearer {secret}"}
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
                response = client.post(_OPENAI_URL, headers=headers, json=payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            detail = redact_text(exc.response.text[:500], (secret,))
            log_provider_call(
                provider="openai",
                model=str(payload.get("model") or ""),
                status=status,
                duration_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                secrets=(secret,),
            )
            raise ProviderCallError(f"openai returned {status}: {detail}") from None
        return response


def _openai_messages(
    messages: Sequence[Mapping[str, object]],
    schema: object,
) -> list[dict[str, str]]:
    converted: list[dict[str, str]] = []
    for message in messages:
        role = str(message.get("role") or "user")
        if role not in {"system", "user", "assistant"}:
            role = "user"
        content = message.get("content")
        text = content if isinstance(content, str) else json.dumps(content, default=str)
        converted.append({"role": role, "content": text})
    converted.append(
        {
            "role": "system",
            "content": "Respond with json matching this schema: " + _schema_hint(schema),
        }
    )
    return converted


def _schema_hint(schema: object) -> str:
    model_json_schema = getattr(schema, "model_json_schema", None)
    if callable(model_json_schema):
        try:
            return json.dumps(model_json_schema())
        except Exception:
            pass
    return str(getattr(schema, "__name__", "object"))


def _message_content(body: object) -> str:
    if not isinstance(body, dict):
        return ""
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return json.dumps(body)
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return json.dumps(body)
    content = message.get("content")
    if isinstance(content, str):
        return content
    return json.dumps(content)


def _parse_schema(schema: object, content: str) -> BaseModel | str | dict[str, Any]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return content
    validate = getattr(schema, "model_validate", None)
    if callable(validate):
        try:
            parsed = validate(data)
        except ValidationError:
            return content
        if isinstance(parsed, BaseModel):
            return parsed
    if isinstance(data, dict):
        return data
    return content


def _tokens(usage: object) -> tuple[int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None
    return _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens"))


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _elapsed(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _resolve_timeout(timeout: httpx.Timeout | float | None = None) -> httpx.Timeout:
    if isinstance(timeout, httpx.Timeout):
        return timeout
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
        value = float(timeout)
        if math.isfinite(value) and value > 0:
            return httpx.Timeout(value, connect=min(_CONNECT_TIMEOUT, value))
    raw = os.environ.get(_TIMEOUT_ENV, "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if math.isfinite(value) and value > 0:
            return httpx.Timeout(value, connect=min(_CONNECT_TIMEOUT, value))
    return _TIMEOUT


def _format_seconds(seconds: float) -> str:
    return f"{seconds:g}s"


def _format_call_error(
    exc: httpx.HTTPError | json.JSONDecodeError,
    *,
    timeout: httpx.Timeout,
    secret: str,
) -> str:
    detail = redact_text(str(exc).strip(), (secret,))
    if isinstance(exc, httpx.TimeoutException):
        if isinstance(exc, httpx.ConnectTimeout):
            kind = "openai connection timed out"
            limit = timeout.connect
        elif isinstance(exc, httpx.WriteTimeout):
            kind = "openai write timed out"
            limit = timeout.write
        elif isinstance(exc, httpx.PoolTimeout):
            kind = "openai connection pool timed out"
            limit = timeout.pool
        else:
            kind = "openai request timed out"
            limit = timeout.read
        base = f"{kind} after {_format_seconds(limit)}" if limit is not None else kind
        if detail and detail.lower() not in _GENERIC_TIMEOUT_DETAILS:
            return f"{base}: {detail[:200]}"
        return base
    if isinstance(exc, json.JSONDecodeError):
        return (
            f"openai returned invalid json: {detail[:200]}"
            if detail
            else "openai returned invalid json"
        )
    if detail:
        return f"openai request failed: {detail[:200]}"
    return f"openai request failed ({type(exc).__name__})"
