import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.core.config import absence_log_line, load_settings
from app.main import app

client = TestClient(app)

_SECRET = "test-not-real"


def _reset_absence_log() -> None:
    config._absence_logged = False


def test_demo_flag_forces_demo_even_when_keys_are_present() -> None:
    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "true",
            "LLM_API_KEY": _SECRET,
            "SEARCH_API_KEY": _SECRET,
            "LLM_PROVIDER": "fixture",
            "SEARCH_PROVIDER": "fixture",
            "LLM_MODEL": "fixture",
        }
    )
    assert settings.demo_mode is True
    assert settings.absent_api_keys == ()
    assert _SECRET not in repr(settings)


def test_empty_environment_is_demo_and_names_both_keys() -> None:
    settings = load_settings({})
    assert settings.demo_mode is True
    assert settings.absent_api_keys == ("LLM_API_KEY", "SEARCH_API_KEY")
    assert settings.database_url == (
        "postgresql+asyncpg://axiom:axiom@localhost:5432/axiom"
    )
    line = absence_log_line(settings.absent_api_keys)
    payload = json.loads(line)
    assert list(payload) == ["absent_keys", "event", "message"]
    assert payload["absent_keys"] == ["LLM_API_KEY", "SEARCH_API_KEY"]
    assert _SECRET not in line


def test_one_missing_key_is_named_and_forces_demo() -> None:
    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _SECRET,
            "SEARCH_API_KEY": "   ",
        }
    )
    assert settings.demo_mode is True
    assert settings.absent_api_keys == ("SEARCH_API_KEY",)
    payload = json.loads(absence_log_line(settings.absent_api_keys))
    assert payload["absent_keys"] == ["SEARCH_API_KEY"]
    assert _SECRET not in json.dumps(payload)


def test_both_keys_and_false_flag_is_live_mode() -> None:
    settings = load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _SECRET,
            "SEARCH_API_KEY": _SECRET,
            "LLM_PROVIDER": "fixture",
            "SEARCH_PROVIDER": "fixture",
            "LLM_MODEL": "fixture",
        }
    )
    assert settings.demo_mode is False
    assert settings.absent_api_keys == ()
    assert settings.llm_provider == "fixture"
    assert settings.search_provider == "fixture"
    assert settings.llm_model == "fixture"
    assert _SECRET not in repr(settings)


def test_unset_flag_with_both_keys_stays_in_demo() -> None:
    settings = load_settings(
        {"LLM_API_KEY": _SECRET, "SEARCH_API_KEY": _SECRET}
    )
    assert settings.demo_mode is True


def test_log_absent_keys_emits_one_structured_line_without_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logger = logging.getLogger("axiom.config")
    logger.handlers.clear()
    logger.propagate = True
    config.log_absent_keys(("LLM_API_KEY",))
    captured = capsys.readouterr()
    line = captured.err.strip() or captured.out.strip()
    payload = json.loads(line)
    assert payload["absent_keys"] == ["LLM_API_KEY"]
    assert _SECRET not in line
    config.log_absent_keys(())
    again = capsys.readouterr()
    assert again.out == "" and again.err == ""


def test_get_settings_logs_missing_keys_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _reset_absence_log()
    logging.getLogger("axiom.config").handlers.clear()
    for name in (
        "LLM_API_KEY",
        "SEARCH_API_KEY",
        "AXIOM_DEMO_MODE",
        "LLM_PROVIDER",
        "SEARCH_PROVIDER",
        "LLM_MODEL",
        "DATABASE_URL",
        "OTEL_EXPORTER_OTLP_ENDPOINT",
    ):
        monkeypatch.delenv(name, raising=False)
    first = config.get_settings()
    second = config.get_settings()
    assert first.demo_mode is True
    assert second.demo_mode is True
    captured = capsys.readouterr()
    lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(lines) == 1
    assert json.loads(lines[0])["absent_keys"] == ["LLM_API_KEY", "SEARCH_API_KEY"]


async def _database_up() -> bool:
    return True


def test_health_reports_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_absence_log()
    monkeypatch.setattr("app.main.database_is_up", _database_up)
    for name in ("LLM_API_KEY", "SEARCH_API_KEY", "AXIOM_DEMO_MODE"):
        monkeypatch.delenv(name, raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "demoMode": True, "database": "up", "provider": "demo"}


def test_health_reports_live_mode_without_echoing_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_absence_log()
    monkeypatch.setenv("AXIOM_DEMO_MODE", "false")
    monkeypatch.setenv("LLM_API_KEY", _SECRET)
    monkeypatch.setenv("SEARCH_API_KEY", _SECRET)
    monkeypatch.setenv("LLM_PROVIDER", "fixture")
    monkeypatch.setenv("SEARCH_PROVIDER", "fixture")
    monkeypatch.setenv("LLM_MODEL", "fixture")
    monkeypatch.setattr("app.main.database_is_up", _database_up)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "demoMode": False,
        "database": "up",
        "provider": "fixture+fixture",
    }
    assert _SECRET not in response.text
