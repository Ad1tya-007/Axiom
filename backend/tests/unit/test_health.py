from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_lists_only_health() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert list(response.json()["paths"]) == ["/health"]
