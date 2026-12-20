import os

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

TEST_API_KEY = "test-local-api-key-12345"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("VALIDATION_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_VERSION", "0.1.0-test")
    monkeypatch.setenv("REQUIRE_API_KEY", "true")
    monkeypatch.setenv("MAX_BATCH_SIZE", "3")
    get_settings.cache_clear()

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()
    os.environ.pop("VALIDATION_API_KEY", None)


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_API_KEY}
