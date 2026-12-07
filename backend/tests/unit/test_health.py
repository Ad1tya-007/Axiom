import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_API_KEY", "SEARCH_API_KEY", "AXIOM_DEMO_MODE"):
        monkeypatch.delenv(name, raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "demoMode": True, "database": "skipped"}


def test_openapi_lists_only_health() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert list(response.json()["paths"]) == ["/health"]
