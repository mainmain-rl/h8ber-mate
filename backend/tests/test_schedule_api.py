"""HTTP-level tests for the schedules API: access control, validation and Kubernetes failures."""

from datetime import datetime

import pytest
from sqlalchemy import select

from src.k8s.argocd import ResumeError
from src.k8s.services import DeploymentNotFound
from src.schedules.db import ScheduleDB
from tests.conftest import auth_headers

FIXED_NOW = datetime(2026, 1, 15, 11, 0)
ACTIVE_WINDOW = {"scale_down_time": "09:00", "scale_up_time": "17:00"}
INACTIVE_WINDOW = {"scale_down_time": "20:00", "scale_up_time": "07:00"}


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr("src.schedules.routes.get_current_time", lambda: FIXED_NOW)


async def add_schedule(db_session, namespace="team-a", **overrides) -> ScheduleDB:
    values = {
        "namespace": namespace,
        "deployment_name": "web",
        "enabled": True,
        "original_replicas": 3,
        "is_scaled_down": False,
        **INACTIVE_WINDOW,
    }
    values.update(overrides)
    schedule = ScheduleDB(**values)
    db_session.add(schedule)
    await db_session.commit()
    await db_session.refresh(schedule)
    return schedule


async def test_list_schedules_is_filtered_by_namespace(client, db_session, admin_user, regular_user):
    await add_schedule(db_session, namespace="team-a")
    await add_schedule(db_session, namespace="team-b")

    as_admin = await client.get("/api/schedules", headers=auth_headers(admin_user))
    as_user = await client.get("/api/schedules", headers=auth_headers(regular_user))

    assert sorted(s["namespace"] for s in as_admin.json()) == ["team-a", "team-b"]
    assert [s["namespace"] for s in as_user.json()] == ["team-a"]


async def test_get_schedule(client, db_session, regular_user):
    own = await add_schedule(db_session, namespace="team-a")
    other = await add_schedule(db_session, namespace="team-b")
    headers = auth_headers(regular_user)

    assert (await client.get(f"/api/schedules/{own.id}", headers=headers)).status_code == 200
    assert (await client.get(f"/api/schedules/{other.id}", headers=headers)).status_code == 403
    assert (await client.get("/api/schedules/999", headers=headers)).status_code == 404


async def test_create_schedule_rejects_namespace_without_access(client, k8s_mock, regular_user):
    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-b", "deployment_name": "web", **INACTIVE_WINDOW},
        headers=auth_headers(regular_user),
    )

    assert response.status_code == 403
    k8s_mock.is_namespace_allowed.assert_not_called()


async def test_create_schedule_rejects_unlabelled_namespace(client, k8s_mock, admin_user):
    k8s_mock.is_namespace_allowed.return_value = False

    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-a", "deployment_name": "web", **INACTIVE_WINDOW},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 403
    assert "is not allowed" in response.json()["detail"]


async def test_create_schedule_unknown_deployment(client, k8s_mock, admin_user):
    k8s_mock.is_namespace_allowed.return_value = True
    k8s_mock.get_deployment_replicas.side_effect = Exception("not found")

    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-a", "deployment_name": "web", **INACTIVE_WINDOW},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 404


async def test_create_schedule_rejects_bad_time_format(client, admin_user):
    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-a", "deployment_name": "web", "scale_down_time": "25:00", "scale_up_time": "07:00"},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 422


async def test_create_schedule_outside_window_does_not_scale(client, k8s_mock, admin_user):
    k8s_mock.is_namespace_allowed.return_value = True
    k8s_mock.get_deployment_replicas.return_value = 2

    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-a", "deployment_name": "web", **INACTIVE_WINDOW},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 201
    assert response.json()["original_replicas"] == 2
    assert response.json()["is_scaled_down"] is False
    k8s_mock.scale_down.assert_not_called()


async def test_create_schedule_inside_window_scales_down(client, k8s_mock, admin_user):
    k8s_mock.is_namespace_allowed.return_value = True
    k8s_mock.get_deployment_replicas.return_value = 2

    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-a", "deployment_name": "web", **ACTIVE_WINDOW},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 201
    assert response.json()["is_scaled_down"] is True
    k8s_mock.scale_down.assert_called_once_with("team-a", "web")


async def test_create_schedule_survives_scale_down_failure(client, k8s_mock, admin_user):
    k8s_mock.is_namespace_allowed.return_value = True
    k8s_mock.get_deployment_replicas.return_value = 2
    k8s_mock.scale_down.side_effect = Exception("api down")

    response = await client.post(
        "/api/schedules",
        json={"namespace": "team-a", "deployment_name": "web", **ACTIVE_WINDOW},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 201
    assert response.json()["is_scaled_down"] is False


async def test_update_schedule_access_and_not_found(client, db_session, regular_user):
    other = await add_schedule(db_session, namespace="team-b")
    headers = auth_headers(regular_user)

    assert (await client.patch("/api/schedules/999", json={"enabled": False}, headers=headers)).status_code == 404
    assert (await client.patch(f"/api/schedules/{other.id}", json={"enabled": False}, headers=headers)).status_code == 403


async def test_update_schedule_times(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session)

    response = await client.patch(
        f"/api/schedules/{schedule.id}",
        json={"scale_down_time": "21:00", "scale_up_time": "06:30"},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 200
    assert response.json()["scale_down_time"] == "21:00"
    assert response.json()["scale_up_time"] == "06:30"
    k8s_mock.scale_down.assert_not_called()


async def test_update_schedule_into_window_scales_down(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session)
    k8s_mock.get_deployment_replicas.return_value = 5

    response = await client.patch(f"/api/schedules/{schedule.id}", json=ACTIVE_WINDOW, headers=auth_headers(admin_user))

    assert response.status_code == 200
    assert response.json()["is_scaled_down"] is True
    assert response.json()["original_replicas"] == 5


async def test_update_schedule_into_window_survives_k8s_failure(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session)
    k8s_mock.get_deployment_replicas.side_effect = Exception("api down")

    response = await client.patch(f"/api/schedules/{schedule.id}", json=ACTIVE_WINDOW, headers=auth_headers(admin_user))

    assert response.status_code == 200
    assert response.json()["is_scaled_down"] is False


async def test_disabling_scaled_down_schedule_restores_replicas(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session, is_scaled_down=True, original_replicas=4, **ACTIVE_WINDOW)

    response = await client.patch(f"/api/schedules/{schedule.id}", json={"enabled": False}, headers=auth_headers(admin_user))

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["is_scaled_down"] is False
    k8s_mock.scale_up.assert_called_once_with("team-a", "web", 4)


async def test_disabling_schedule_survives_scale_up_failure(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session, is_scaled_down=True, original_replicas=4, **ACTIVE_WINDOW)
    k8s_mock.scale_up.side_effect = Exception("api down")

    response = await client.patch(f"/api/schedules/{schedule.id}", json={"enabled": False}, headers=auth_headers(admin_user))

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["is_scaled_down"] is True


async def test_delete_schedule_access_and_not_found(client, db_session, regular_user):
    other = await add_schedule(db_session, namespace="team-b")
    headers = auth_headers(regular_user)

    assert (await client.delete("/api/schedules/999", headers=headers)).status_code == 404
    assert (await client.delete(f"/api/schedules/{other.id}", headers=headers)).status_code == 403


async def test_delete_scaled_down_schedule_restores_replicas(client, db_session, k8s_mock, admin_user, session_factory):
    schedule = await add_schedule(db_session, is_scaled_down=True, original_replicas=4, **ACTIVE_WINDOW)

    response = await client.delete(f"/api/schedules/{schedule.id}", headers=auth_headers(admin_user))

    assert response.status_code == 204
    k8s_mock.scale_up.assert_called_once_with("team-a", "web", 4)
    async with session_factory() as session:
        assert (await session.execute(select(ScheduleDB))).scalars().all() == []


async def test_schedule_is_kept_when_argocd_cannot_be_resumed(client, db_session, k8s_mock, admin_user, session_factory):
    schedule = await add_schedule(db_session, is_scaled_down=True, original_replicas=4, **ACTIVE_WINDOW)
    k8s_mock.scale_up.side_effect = ResumeError("argocd down")

    response = await client.delete(f"/api/schedules/{schedule.id}", headers=auth_headers(admin_user))

    assert response.status_code == 502
    async with session_factory() as session:
        kept = (await session.execute(select(ScheduleDB))).scalars().one()
        assert kept.is_scaled_down is True  # so the next try, or the scheduler, resumes ArgoCD


async def test_schedule_is_kept_when_scale_up_fails(client, db_session, k8s_mock, admin_user, session_factory):
    schedule = await add_schedule(db_session, is_scaled_down=True, original_replicas=4, **ACTIVE_WINDOW)
    k8s_mock.scale_up.side_effect = Exception("(409) Conflict")

    response = await client.delete(f"/api/schedules/{schedule.id}", headers=auth_headers(admin_user))

    assert response.status_code == 502
    async with session_factory() as session:
        kept = (await session.execute(select(ScheduleDB))).scalars().one()
        assert (kept.is_scaled_down, kept.original_replicas) == (True, 4)


async def test_schedule_of_a_deleted_deployment_can_be_deleted(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session, is_scaled_down=True, original_replicas=4, **ACTIVE_WINDOW)
    k8s_mock.scale_up.side_effect = DeploymentNotFound("gone")

    response = await client.delete(f"/api/schedules/{schedule.id}", headers=auth_headers(admin_user))

    assert response.status_code == 204


async def test_update_does_not_scale_down_without_the_namespace_label(client, db_session, k8s_mock, admin_user):
    schedule = await add_schedule(db_session)
    k8s_mock.is_namespace_allowed.return_value = False

    response = await client.patch(f"/api/schedules/{schedule.id}", json=ACTIVE_WINDOW, headers=auth_headers(admin_user))

    assert response.status_code == 200
    k8s_mock.scale_down.assert_not_called()
