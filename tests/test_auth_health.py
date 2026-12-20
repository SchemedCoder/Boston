from fastapi.testclient import TestClient

from app.config import get_settings


def test_liveness_probe(client: TestClient) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "alive"
    assert body["version"] == "0.1.0-test"


def test_readiness_probe_ready(client: TestClient) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert "X-Request-ID" in response.headers


def test_readiness_probe_fails_without_secret(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("VALIDATION_API_KEY", "")
    get_settings.cache_clear()

    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"


def test_validate_rejects_missing_api_key(client: TestClient) -> None:
    response = client.post("/v1/validate", json={"record": {}})
    assert response.status_code == 401


def test_validate_rejects_invalid_api_key(client: TestClient) -> None:
    response = client.post(
        "/v1/validate",
        headers={"X-API-Key": "wrong-key"},
        json={"record": {}},
    )
    assert response.status_code == 401


def test_request_id_is_propagated(client: TestClient) -> None:
    response = client.get("/", headers={"X-Request-ID": "custom-trace-42"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "custom-trace-42"
