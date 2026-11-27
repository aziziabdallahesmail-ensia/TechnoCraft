"""Local authentication does not depend on a hosted identity service."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from technocraft_backend.api import create_app
from technocraft_backend.config import Settings


@pytest.fixture
def auth_client():
    settings = Settings(
        database_url="postgresql://postgres:unused@localhost/postgres",
        api_token="private-auth-test-token",
    )
    store = SimpleNamespace(pool=SimpleNamespace(conninfo=settings.database_url))
    with TestClient(create_app(settings, store=store)) as client:
        yield client, settings


def test_local_backend_token_and_health(auth_client):
    client, settings = auth_client
    assert client.get("/healthz").status_code == 200
    assert client.get("/auth/me").status_code == 401
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {settings.api_token}"})
    assert response.status_code == 200
    assert response.json() == {
        "subject": "backend",
        "authentication": "backend_token",
        "role": "admin",
    }


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer invalid",
        "Bearer",
        "Bearer private-auth-test-token-extra",
        "Basic private-auth-test-token",
        "Bearer eyJhbGciOiJIUzI1NiJ9.invalid.invalid",
        "Bearer sb_publishable_not_a_backend_token",
        "Bearer sb_secret_not_a_backend_token",
    ],
)
def test_only_the_configured_private_token_is_accepted(auth_client, authorization):
    client, _ = auth_client
    response = client.get("/auth/me", headers={"Authorization": authorization})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_all_monitoring_routes_require_auth_before_database_access(auth_client):
    client, _ = auth_client
    for path in (
        "/dashboard/summary",
        "/dashboard/trends",
        "/dashboard/breakdown",
        "/merchants",
        "/merchants/example",
        "/transactions",
        "/transactions/1",
        "/filters",
        "/data/status",
        "/anomalies",
        "/anomalies/1/explanation",
        "/model",
        "/profiling/clusters",
        "/profiling/clusters/1?run_id=1",
        "/profiling/merchants/example",
        "/model/lab",
        "/insights/status",
        "/anomalies/1/xai",
        "/triage",
        "/network/incidents",
        "/merchants/example/brief",
        "/forecast",
    ):
        assert client.get(path).status_code == 401
