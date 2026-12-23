"""Tests for the health probes and Kubernetes listing endpoints."""

from unittest.mock import AsyncMock

from src.schedules import DeploymentInfo
from src.shared.database.database import get_db
from tests.conftest import auth_headers


async def test_health_endpoints(client):
    health = await client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

    ready = await client.get("/api/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "connected"}

    live = await client.get("/api/live")
    assert live.json() == {"status": "alive"}


async def test_health_endpoints_report_database_errors(app, client):
    broken = AsyncMock()
    broken.execute.side_effect = RuntimeError("db down")

    async def broken_db():
        yield broken

    app.dependency_overrides[get_db] = broken_db

    health = await client.get("/api/health")
    assert health.status_code == 500
    assert health.json() == {"status": "unhealthy", "database": "error", "error": "db down"}

    ready = await client.get("/api/ready")
    assert ready.status_code == 503
    assert ready.json()["status"] == "not_ready"


async def test_list_namespaces_filters_by_user(client, k8s_mock, admin_user, regular_user):
    k8s_mock.list_allowed_namespaces.return_value = ["team-a", "team-b"]

    as_admin = await client.get("/api/namespaces", headers=auth_headers(admin_user))
    as_user = await client.get("/api/namespaces", headers=auth_headers(regular_user))

    assert as_admin.json() == ["team-a", "team-b"]
    assert as_user.json() == ["team-a"]


async def test_list_namespaces_reports_k8s_errors(client, k8s_mock, admin_user):
    k8s_mock.list_allowed_namespaces.side_effect = Exception("boom")

    response = await client.get("/api/namespaces", headers=auth_headers(admin_user))

    assert response.status_code == 500
    assert "boom" in response.json()["detail"]


async def test_list_deployments(client, k8s_mock, regular_user):
    k8s_mock.list_deployments.return_value = [DeploymentInfo(name="web", namespace="team-a", replicas=2, available_replicas=2)]

    response = await client.get("/api/namespaces/team-a/deployments", headers=auth_headers(regular_user))

    assert response.status_code == 200
    assert response.json()[0]["name"] == "web"
    k8s_mock.list_deployments.assert_called_once_with("team-a")


async def test_list_deployments_forbidden_namespace(client, k8s_mock, regular_user):
    response = await client.get("/api/namespaces/team-b/deployments", headers=auth_headers(regular_user))

    assert response.status_code == 403
    k8s_mock.list_deployments.assert_not_called()


async def test_list_deployments_reports_k8s_errors(client, k8s_mock, admin_user):
    k8s_mock.list_deployments.side_effect = Exception("boom")

    response = await client.get("/api/namespaces/team-a/deployments", headers=auth_headers(admin_user))

    assert response.status_code == 500
