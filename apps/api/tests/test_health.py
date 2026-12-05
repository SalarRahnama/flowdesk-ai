import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from flowdesk.health import create_app
from flowdesk.settings import Settings

ENV = {
    "FLOWDESK_DB_HOST": "db",
    "FLOWDESK_DATABASE_PASSWORD": "synthetic-password-for-test",
    "FLOWDESK_REDIS_URL": "redis://redis:6379/0",
    "FLOWDESK_QUEUE_NAMESPACE": "flowdesk-test",
}


async def available() -> None:
    pass


async def unavailable() -> None:
    raise ConnectionError("synthetic-secret-must-not-leak")


async def slow() -> None:
    await asyncio.sleep(5)


@pytest.fixture(autouse=True)
def staff_config(monkeypatch):
    monkeypatch.setenv("FLOWDESK_AUTH_MODE", "test")
    monkeypatch.setenv("FLOWDESK_PUBLIC_ORIGIN", "http://127.0.0.1:3000")
    monkeypatch.setenv("FLOWDESK_CSRF_KEY", "01" * 32)


def test_settings_validates_required_and_bounded_values():
    assert Settings.from_env(ENV).db_port == 5432
    with pytest.raises(ValidationError):
        Settings.from_env({})
    for changes in (
        {"FLOWDESK_DATABASE_PASSWORD": "short"},
        {"FLOWDESK_REDIS_URL": "http://redis"},
        {"FLOWDESK_QUEUE_NAMESPACE": "unscoped"},
        {"FLOWDESK_READY_TIMEOUT_SECONDS": "10"},
    ):
        with pytest.raises(ValidationError):
            Settings.from_env(ENV | changes)


def test_invalid_config_stops_startup_without_leaking_details(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="FlowDesk configuration is missing or invalid"):
        with TestClient(create_app()):
            pytest.fail("application started with missing settings")


def test_liveness_is_independent_of_dependencies():
    async def must_not_call() -> None:
        pytest.fail("liveness called a dependency")

    with TestClient(create_app(Settings.from_env(ENV), must_not_call, must_not_call)) as client:
        response = client.get("/health/live")
    assert response.status_code == 200 and response.json() == {"status": "live"}
    assert response.headers["cache-control"] == "no-store"


def test_readiness_and_openapi_report_success():
    with TestClient(create_app(Settings.from_env(ENV), available, available)) as client:
        response = client.get("/health/ready")
        openapi = client.get("/openapi.json").json()
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "available", "redis": "available"}
    assert "503" in openapi["paths"]["/health/ready"]["get"]["responses"]


@pytest.mark.parametrize("dependency", ["database", "redis"])
def test_failed_dependency_returns_safe_503(dependency, caplog):
    db = unavailable if dependency == "database" else available
    redis = unavailable if dependency == "redis" else available
    with TestClient(create_app(Settings.from_env(ENV), db, redis)) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert response.json()[dependency] == "unavailable"
    assert "synthetic-secret" not in response.text + caplog.text
    assert response.headers["cache-control"] == "no-store"


def test_two_slow_dependencies_share_a_bounded_probe_window():
    settings = Settings.from_env(ENV | {"FLOWDESK_READY_TIMEOUT_SECONDS": "0.15"})
    with TestClient(create_app(settings, slow, slow)) as client:
        started = time.monotonic()
        response = client.get("/health/ready")
        elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "database": "unavailable",
        "redis": "unavailable",
    }
    assert elapsed < 0.8
