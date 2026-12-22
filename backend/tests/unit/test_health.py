import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


async def _database_up() -> bool:
    return True


async def _database_down() -> bool:
    return False


def test_health_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.main.database_is_up", _database_up)
    for name in ("LLM_API_KEY", "SEARCH_API_KEY", "AXIOM_DEMO_MODE"):
        monkeypatch.delenv(name, raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "demoMode": True, "database": "up", "provider": "demo"}


def test_health_reports_database_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.main.database_is_up", _database_down)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["database"] == "down"


def test_openapi_lists_health_and_runs() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert set(response.json()["paths"]) == {
        "/health",
        "/api/auth/session",
        "/api/auth/me",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/change-password",
        "/api/auth/google/start",
        "/api/auth/google/callback",
        "/api/auth/forgot-password",
        "/api/auth/reset-password",
        "/api/billing/plans",
        "/api/billing/summary",
        "/api/billing/checkout",
        "/api/billing/checkout/sync",
        "/api/billing/portal",
        "/api/billing/webhook",
        "/api/runs",
        "/api/runs/seed-documents/extract",
        "/api/runs/summary",
        "/api/runs/{run_id}",
        "/api/runs/{run_id}/approve",
        "/api/runs/{run_id}/cancel",
        "/api/runs/{run_id}/collected/download",
        "/api/runs/{run_id}/events",
        "/api/runs/{run_id}/events-ticket",
        "/api/runs/{run_id}/follow-up",
        "/api/runs/{run_id}/graph",
        "/api/runs/{run_id}/pause",
        "/api/runs/{run_id}/plan/approve",
        "/api/runs/{run_id}/plan/replan",
        "/api/runs/{run_id}/report",
        "/api/runs/{run_id}/report/download",
        "/api/runs/{run_id}/resume",
        "/api/runs/{run_id}/revise",
        "/api/runs/{run_id}/share",
        "/api/runs/{run_id}/trace",
        "/api/runs/{run_id}/trace/download",
        "/api/share/{token}",
        "/api/share/{token}/download",
        "/api/evaluations/run",
        "/api/evaluations/results",
        "/api/evaluations/export",
        "/api/admin/guard-events",
        "/api/admin/guard-events/export",
        "/api/admin/billing/overview",
        "/api/admin/billing/accounts",
        "/api/admin/billing/webhooks",
        "/api/profiles",
        "/api/profiles/{profile_id}",
    }
