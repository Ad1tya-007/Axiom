"""Settings loaded from the process environment.

This module does not read a dotenv file and does not embed secret values.
Copy `.env.example` into the environment of the process that starts the API.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, SecretStr

DEFAULT_DATABASE_URL = "postgresql+asyncpg://axiom:axiom@localhost:5432/axiom"
DEFAULT_APP_PUBLIC_URL = "http://localhost:3000"
DEFAULT_SESSION_COOKIE_NAME = "axiom_session"
DEFAULT_SESSION_TTL_DAYS = 14
DEFAULT_PROMPT_GUARD_MODE = "enforce"
DEFAULT_PROMPT_GUARD_FAIL_MODE = "fail_closed"
DEFAULT_PROMPT_GUARD_MODEL = "gpt-4o-mini"
DEFAULT_PROMPT_GUARD_TIMEOUT_SECONDS = 5.0
DEFAULT_PROMPT_GUARD_AUDIT_DB = True
DEFAULT_PROMPT_GUARD_STORE_PREVIEW = True
DEFAULT_RUN_CREATE_RATE_LIMIT = 10
DEFAULT_RUN_CREATE_RATE_WINDOW_SECONDS = 300
DEFAULT_BILLING_FREE_MONTHLY_RUNS = 5
DEFAULT_BILLING_PRO_MONTHLY_RUNS = 50
DEFAULT_BILLING_PACK_SMALL_RUNS = 20
DEFAULT_BILLING_PACK_LARGE_RUNS = 50
DEFAULT_BILLING_PRO_MONTHLY_PRICE_CENTS = 1900
DEFAULT_BILLING_PRO_ANNUAL_PRICE_CENTS = 19000
DEFAULT_BILLING_PACK_SMALL_PRICE_CENTS = 900
DEFAULT_BILLING_PACK_LARGE_PRICE_CENTS = 1900
DEFAULT_BILLING_PAST_DUE_GRACE_DAYS = 3
_VALID_PROMPT_GUARD_MODES = frozenset({"enforce", "shadow", "off"})
_VALID_PROMPT_GUARD_FAIL_MODES = frozenset({"fail_closed", "fail_open"})
DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)

_API_KEY_NAMES = ("LLM_API_KEY", "SEARCH_API_KEY")
_LOGGER_NAME = "axiom.config"
_VALID_SSLMODES = frozenset(
    {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
)
_ASYNCPG_DROPPED_PARAMS = frozenset({"sslmode", "channel_binding"})
_absence_logged = False


class Settings(BaseModel):
    """Typed process configuration. API keys are redacted in ``repr``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    database_url: str
    database_connect_args: dict[str, object]
    psycopg_database_url: str
    cors_origins: tuple[str, ...]
    cors_origin_regex: str | None
    llm_provider: str
    llm_api_key: SecretStr
    llm_model: str
    search_provider: str
    search_api_key: SecretStr
    otel_exporter_otlp_endpoint: str
    demo_mode: bool
    absent_api_keys: tuple[str, ...]
    app_public_url: str = DEFAULT_APP_PUBLIC_URL
    axiom_env: str = "development"
    session_secret: SecretStr = SecretStr("")
    session_cookie_name: str = DEFAULT_SESSION_COOKIE_NAME
    session_cookie_secure: bool = False
    session_ttl_days: int = DEFAULT_SESSION_TTL_DAYS
    admin_seed_email: str = ""
    admin_seed_password: SecretStr = SecretStr("")
    admin_seed_name: str = "Admin"
    admin_seed_reset_password: bool = False
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    resend_api_key: SecretStr = SecretStr("")
    email_from: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_use_tls: bool = True
    prompt_guard_mode: str = DEFAULT_PROMPT_GUARD_MODE
    prompt_guard_fail_mode: str = DEFAULT_PROMPT_GUARD_FAIL_MODE
    prompt_guard_model: str = DEFAULT_PROMPT_GUARD_MODEL
    prompt_guard_timeout_seconds: float = DEFAULT_PROMPT_GUARD_TIMEOUT_SECONDS
    prompt_guard_audit_db: bool = DEFAULT_PROMPT_GUARD_AUDIT_DB
    prompt_guard_store_preview: bool = DEFAULT_PROMPT_GUARD_STORE_PREVIEW
    run_create_rate_limit: int = DEFAULT_RUN_CREATE_RATE_LIMIT
    run_create_rate_window_seconds: int = DEFAULT_RUN_CREATE_RATE_WINDOW_SECONDS
    billing_enabled: bool = False
    stripe_secret_key: SecretStr = SecretStr("")
    stripe_webhook_secret: SecretStr = SecretStr("")
    stripe_price_pro_monthly: str = ""
    stripe_price_pro_annual: str = ""
    stripe_price_pack_small: str = ""
    stripe_price_pack_large: str = ""
    stripe_portal_configuration_id: str = ""
    stripe_automatic_tax: bool = False
    billing_free_monthly_runs: int = DEFAULT_BILLING_FREE_MONTHLY_RUNS
    billing_pro_monthly_runs: int = DEFAULT_BILLING_PRO_MONTHLY_RUNS
    billing_pack_small_runs: int = DEFAULT_BILLING_PACK_SMALL_RUNS
    billing_pack_large_runs: int = DEFAULT_BILLING_PACK_LARGE_RUNS
    billing_pro_monthly_price_cents: int = DEFAULT_BILLING_PRO_MONTHLY_PRICE_CENTS
    billing_pro_annual_price_cents: int = DEFAULT_BILLING_PRO_ANNUAL_PRICE_CENTS
    billing_pack_small_price_cents: int = DEFAULT_BILLING_PACK_SMALL_PRICE_CENTS
    billing_pack_large_price_cents: int = DEFAULT_BILLING_PACK_LARGE_PRICE_CENTS
    billing_past_due_grace_days: int = DEFAULT_BILLING_PAST_DUE_GRACE_DAYS

    @property
    def google_oauth_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret.get_secret_value())

    @property
    def stripe_api_configured(self) -> bool:
        return bool(self.stripe_secret_key.get_secret_value())

    @property
    def stripe_webhook_configured(self) -> bool:
        return bool(self.stripe_webhook_secret.get_secret_value())


def _parse_bool(raw: str, *, default: bool) -> bool:
    folded = raw.strip().lower()
    if folded in {"true", "1", "yes"}:
        return True
    if folded in {"false", "0", "no"}:
        return False
    return default


def _parse_int(raw: str, *, default: int, minimum: int = 1) -> int:
    try:
        parsed = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, parsed)


def _parse_float(raw: str, *, default: float, minimum: float = 0.5) -> float:
    try:
        parsed = float(raw.strip())
    except ValueError:
        return default
    if parsed != parsed or parsed in {float("inf"), float("-inf")}:
        return default
    return max(minimum, parsed)


def _parse_choice(raw: str, *, valid: frozenset[str], default: str) -> str:
    folded = raw.strip().lower()
    return folded if folded in valid else default


def _is_local_url(url: str) -> bool:
    lower = url.lower()
    return lower.startswith(("http://localhost", "http://127.0.0.1"))


def _clean(environ: Mapping[str, str], name: str) -> str:
    return environ.get(name, "").strip()


def _normalize_scheme(url: str, target_scheme: str) -> str:
    for prefix in (
        "postgresql+asyncpg://",
        "postgres+asyncpg://",
        "postgresql://",
        "postgres://",
    ):
        if url.startswith(prefix):
            return target_scheme + url[len(prefix) :]
    return url


def normalize_asyncpg_url(raw_url: str) -> tuple[str, dict[str, object]]:
    """Normalize a Postgres URL for SQLAlchemy's asyncpg engine.

    Converts ``postgres://``, ``postgresql://``, and ``postgres+asyncpg://`` to
    ``postgresql+asyncpg://`` and translates ``sslmode`` into asyncpg's ``ssl``
    connect argument while stripping libpq-only parameters (``sslmode``,
    ``channel_binding``) that asyncpg rejects.
    """

    normalized = _normalize_scheme(raw_url.strip(), "postgresql+asyncpg://")
    parsed = urlsplit(normalized)
    if not parsed.query:
        return normalized, {}

    sslmode: str | None = None
    has_ssl = False
    kept: list[tuple[str, str]] = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        lower = key.lower()
        if lower == "sslmode":
            candidate = value.strip().lower()
            if candidate in _VALID_SSLMODES:
                sslmode = candidate
            continue
        if lower in _ASYNCPG_DROPPED_PARAMS:
            continue
        if lower == "ssl":
            has_ssl = True
        kept.append((key, value))

    rebuilt = urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urlencode(kept, doseq=True),
            parsed.fragment,
        )
    )
    connect_args: dict[str, object] = {}
    if sslmode is not None and not has_ssl:
        connect_args["ssl"] = sslmode
    return rebuilt, connect_args


def normalize_psycopg_url(raw_url: str) -> str:
    """Normalize a Postgres URL for psycopg / LangGraph checkpointing.

    Converts ``postgresql+asyncpg://``, ``postgres+asyncpg://``, and
    ``postgres://`` to ``postgresql://`` while preserving ``sslmode`` and
    other libpq parameters.
    """

    normalized = _normalize_scheme(raw_url.strip(), "postgresql://")
    parsed = urlsplit(normalized)
    if not parsed.query:
        return normalized

    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    if any(key.lower() == "sslmode" for key, _ in pairs):
        return normalized

    converted: list[tuple[str, str]] = []
    changed = False
    for key, value in pairs:
        if key.lower() == "ssl":
            changed = True
            candidate = value.strip().lower()
            if candidate in _VALID_SSLMODES:
                converted.append(("sslmode", candidate))
            elif candidate in {"true", "1", "yes"}:
                converted.append(("sslmode", "require"))
            elif candidate in {"false", "0", "no"}:
                converted.append(("sslmode", "disable"))
            continue
        converted.append((key, value))
    if not changed:
        return normalized
    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urlencode(converted, doseq=True),
            parsed.fragment,
        )
    )


def parse_cors_origins(raw: str) -> tuple[str, ...]:
    """Parse comma-separated origins, stripping whitespace and trailing slashes."""

    origins = tuple(
        dict.fromkeys(
            origin
            for item in raw.split(",")
            if (origin := item.strip().rstrip("/"))
        )
    )
    return origins or DEFAULT_CORS_ORIGINS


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

    raw_database_url = _clean(env, "DATABASE_URL") or DEFAULT_DATABASE_URL
    database_url, database_connect_args = normalize_asyncpg_url(raw_database_url)
    psycopg_database_url = normalize_psycopg_url(raw_database_url)
    cors_origins = parse_cors_origins(_clean(env, "CORS_ORIGINS"))
    cors_origin_regex = _clean(env, "CORS_ORIGIN_REGEX") or None

    app_public_url = (_clean(env, "APP_PUBLIC_URL") or DEFAULT_APP_PUBLIC_URL).rstrip("/")
    default_env = "development" if _is_local_url(app_public_url) else "production"
    axiom_env = (_clean(env, "AXIOM_ENV") or default_env).lower()
    session_cookie_secure = _parse_bool(
        _clean(env, "SESSION_COOKIE_SECURE"),
        default=app_public_url.lower().startswith("https://"),
    )
    session_ttl_days = _parse_int(
        _clean(env, "SESSION_TTL_DAYS"),
        default=DEFAULT_SESSION_TTL_DAYS,
        minimum=1,
    )

    return Settings(
        database_url=database_url,
        database_connect_args=database_connect_args,
        psycopg_database_url=psycopg_database_url,
        cors_origins=cors_origins,
        cors_origin_regex=cors_origin_regex,
        llm_provider=_clean(env, "LLM_PROVIDER"),
        llm_api_key=SecretStr(key_values["LLM_API_KEY"]),
        llm_model=_clean(env, "LLM_MODEL"),
        search_provider=_clean(env, "SEARCH_PROVIDER"),
        search_api_key=SecretStr(key_values["SEARCH_API_KEY"]),
        otel_exporter_otlp_endpoint=_clean(env, "OTEL_EXPORTER_OTLP_ENDPOINT"),
        demo_mode=demo_mode,
        absent_api_keys=absent_api_keys,
        app_public_url=app_public_url,
        axiom_env=axiom_env,
        session_secret=SecretStr(_clean(env, "SESSION_SECRET")),
        session_cookie_name=_clean(env, "SESSION_COOKIE_NAME") or DEFAULT_SESSION_COOKIE_NAME,
        session_cookie_secure=session_cookie_secure,
        session_ttl_days=session_ttl_days,
        admin_seed_email=_clean(env, "ADMIN_SEED_EMAIL").lower(),
        admin_seed_password=SecretStr(_clean(env, "ADMIN_SEED_PASSWORD")),
        admin_seed_name=_clean(env, "ADMIN_SEED_NAME") or "Admin",
        admin_seed_reset_password=_parse_bool(
            _clean(env, "ADMIN_SEED_RESET_PASSWORD"), default=False
        ),
        google_client_id=_clean(env, "GOOGLE_CLIENT_ID"),
        google_client_secret=SecretStr(_clean(env, "GOOGLE_CLIENT_SECRET")),
        resend_api_key=SecretStr(_clean(env, "RESEND_API_KEY")),
        email_from=_clean(env, "EMAIL_FROM"),
        smtp_host=_clean(env, "SMTP_HOST"),
        smtp_port=_parse_int(_clean(env, "SMTP_PORT"), default=587, minimum=1),
        smtp_username=_clean(env, "SMTP_USERNAME"),
        smtp_password=SecretStr(_clean(env, "SMTP_PASSWORD")),
        smtp_use_tls=_parse_bool(_clean(env, "SMTP_USE_TLS"), default=True),
        prompt_guard_mode=_parse_choice(
            _clean(env, "PROMPT_GUARD_MODE"),
            valid=_VALID_PROMPT_GUARD_MODES,
            default=DEFAULT_PROMPT_GUARD_MODE,
        ),
        prompt_guard_fail_mode=_parse_choice(
            _clean(env, "PROMPT_GUARD_FAIL_MODE"),
            valid=_VALID_PROMPT_GUARD_FAIL_MODES,
            default=DEFAULT_PROMPT_GUARD_FAIL_MODE,
        ),
        prompt_guard_model=_clean(env, "PROMPT_GUARD_MODEL") or DEFAULT_PROMPT_GUARD_MODEL,
        prompt_guard_timeout_seconds=_parse_float(
            _clean(env, "PROMPT_GUARD_TIMEOUT_SECONDS"),
            default=DEFAULT_PROMPT_GUARD_TIMEOUT_SECONDS,
            minimum=0.5,
        ),
        prompt_guard_audit_db=_parse_bool(
            _clean(env, "PROMPT_GUARD_AUDIT_DB"),
            default=DEFAULT_PROMPT_GUARD_AUDIT_DB,
        ),
        prompt_guard_store_preview=_parse_bool(
            _clean(env, "PROMPT_GUARD_STORE_PREVIEW"),
            default=DEFAULT_PROMPT_GUARD_STORE_PREVIEW,
        ),
        run_create_rate_limit=_parse_int(
            _clean(env, "RUN_CREATE_RATE_LIMIT"),
            default=DEFAULT_RUN_CREATE_RATE_LIMIT,
            minimum=0,
        ),
        run_create_rate_window_seconds=_parse_int(
            _clean(env, "RUN_CREATE_RATE_WINDOW_SECONDS"),
            default=DEFAULT_RUN_CREATE_RATE_WINDOW_SECONDS,
            minimum=1,
        ),
        billing_enabled=_parse_bool(_clean(env, "BILLING_ENABLED"), default=False),
        stripe_secret_key=SecretStr(_clean(env, "STRIPE_SECRET_KEY")),
        stripe_webhook_secret=SecretStr(_clean(env, "STRIPE_WEBHOOK_SECRET")),
        stripe_price_pro_monthly=_clean(env, "STRIPE_PRICE_PRO_MONTHLY"),
        stripe_price_pro_annual=_clean(env, "STRIPE_PRICE_PRO_ANNUAL"),
        stripe_price_pack_small=_clean(env, "STRIPE_PRICE_PACK_SMALL"),
        stripe_price_pack_large=_clean(env, "STRIPE_PRICE_PACK_LARGE"),
        stripe_portal_configuration_id=_clean(env, "STRIPE_PORTAL_CONFIGURATION_ID"),
        stripe_automatic_tax=_parse_bool(
            _clean(env, "STRIPE_AUTOMATIC_TAX"), default=False
        ),
        billing_free_monthly_runs=_parse_int(
            _clean(env, "BILLING_FREE_MONTHLY_RUNS"),
            default=DEFAULT_BILLING_FREE_MONTHLY_RUNS,
            minimum=0,
        ),
        billing_pro_monthly_runs=_parse_int(
            _clean(env, "BILLING_PRO_MONTHLY_RUNS"),
            default=DEFAULT_BILLING_PRO_MONTHLY_RUNS,
            minimum=1,
        ),
        billing_pack_small_runs=_parse_int(
            _clean(env, "BILLING_PACK_SMALL_RUNS"),
            default=DEFAULT_BILLING_PACK_SMALL_RUNS,
            minimum=1,
        ),
        billing_pack_large_runs=_parse_int(
            _clean(env, "BILLING_PACK_LARGE_RUNS"),
            default=DEFAULT_BILLING_PACK_LARGE_RUNS,
            minimum=1,
        ),
        billing_pro_monthly_price_cents=_parse_int(
            _clean(env, "BILLING_PRO_MONTHLY_PRICE_CENTS"),
            default=DEFAULT_BILLING_PRO_MONTHLY_PRICE_CENTS,
            minimum=100,
        ),
        billing_pro_annual_price_cents=_parse_int(
            _clean(env, "BILLING_PRO_ANNUAL_PRICE_CENTS"),
            default=DEFAULT_BILLING_PRO_ANNUAL_PRICE_CENTS,
            minimum=100,
        ),
        billing_pack_small_price_cents=_parse_int(
            _clean(env, "BILLING_PACK_SMALL_PRICE_CENTS"),
            default=DEFAULT_BILLING_PACK_SMALL_PRICE_CENTS,
            minimum=100,
        ),
        billing_pack_large_price_cents=_parse_int(
            _clean(env, "BILLING_PACK_LARGE_PRICE_CENTS"),
            default=DEFAULT_BILLING_PACK_LARGE_PRICE_CENTS,
            minimum=100,
        ),
        billing_past_due_grace_days=_parse_int(
            _clean(env, "BILLING_PAST_DUE_GRACE_DAYS"),
            default=DEFAULT_BILLING_PAST_DUE_GRACE_DAYS,
            minimum=0,
        ),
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
