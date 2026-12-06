"""Settings loaded from the process environment.

This module does not read a dotenv file and does not embed secret values.
Copy `.env.example` into the environment of the process that starts the API.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, SecretStr

DEFAULT_DATABASE_URL = "postgresql+asyncpg://axiom:axiom@localhost:5432/axiom"

_API_KEY_NAMES = ("LLM_API_KEY", "SEARCH_API_KEY")
_LOGGER_NAME = "axiom.config"
_absence_logged = False


class Settings(BaseModel):
    """Typed process configuration. API keys are redacted in ``repr``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    database_url: str
    llm_provider: str
    llm_api_key: SecretStr
    llm_model: str
    search_provider: str
    search_api_key: SecretStr
    otel_exporter_otlp_endpoint: str
    demo_mode: bool
    absent_api_keys: tuple[str, ...]


def _clean(environ: Mapping[str, str], name: str) -> str:
    return environ.get(name, "").strip()


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build settings from ``environ``, or from ``os.environ`` when omitted.

    Demo mode is on when ``AXIOM_DEMO_MODE`` is ``true``, when either API key
    is empty, or when the flag is anything other than ``false``. Live mode
    requires ``AXIOM_DEMO_MODE=false`` and both API keys.
    """

    env: Mapping[str, str] = os.environ if environ is None else environ
    key_values = {name: _clean(env, name) for name in _API_KEY_NAMES}
    absent_api_keys = tuple(name for name in _API_KEY_NAMES if not key_values[name])
    flag = _clean(env, "AXIOM_DEMO_MODE").lower()
    # Live mode is the one explicit case. A true flag, a missing key, or an
    # omitted flag all stay in demo mode.
    demo_mode = flag != "false" or bool(absent_api_keys)

    return Settings(
        database_url=_clean(env, "DATABASE_URL") or DEFAULT_DATABASE_URL,
        llm_provider=_clean(env, "LLM_PROVIDER"),
        llm_api_key=SecretStr(key_values["LLM_API_KEY"]),
        llm_model=_clean(env, "LLM_MODEL"),
        search_provider=_clean(env, "SEARCH_PROVIDER"),
        search_api_key=SecretStr(key_values["SEARCH_API_KEY"]),
        otel_exporter_otlp_endpoint=_clean(env, "OTEL_EXPORTER_OTLP_ENDPOINT"),
        demo_mode=demo_mode,
        absent_api_keys=absent_api_keys,
    )


def absence_log_line(absent_api_keys: tuple[str, ...]) -> str:
    """One JSON object naming the missing key variables. Values are omitted."""

    return json.dumps(
        {
            "event": "config.demo_mode",
            "message": "Missing API key forces demo mode",
            "absent_keys": list(absent_api_keys),
        },
        sort_keys=True,
    )


def log_absent_keys(absent_api_keys: tuple[str, ...]) -> None:
    if not absent_api_keys:
        return
    logger = logging.getLogger(_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    logger.info(absence_log_line(absent_api_keys))


def get_settings() -> Settings:
    """Load settings and, once per process, log any missing API key names."""

    global _absence_logged
    settings = load_settings()
    if settings.absent_api_keys and not _absence_logged:
        log_absent_keys(settings.absent_api_keys)
        _absence_logged = True
    return settings
