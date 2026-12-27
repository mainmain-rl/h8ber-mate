"""Regression tests for the audit findings."""

from pathlib import Path

import pytest
from pydantic import ValidationError

import main
from src.schedules.models import ScheduleCreate
from src.schedules.services import is_in_hibernation_period
from src.shared.settings import Settings

from .conftest import auth_headers

SCHEDULE = {"namespace": "team-a", "deployment_name": "web", "scale_down_time": "00:00", "scale_up_time": "23:59"}


def test_only_files_inside_the_static_folder_are_served(tmp_path: Path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "ok.txt").write_text("ok")
    (tmp_path / "secret.txt").write_text("secret")
    assert main.static_file(static, "ok.txt") == (static / "ok.txt").resolve()
    for path in ("../secret.txt", str(tmp_path / "secret.txt"), "a\0b"):
        assert main.static_file(static, path) is None


def test_public_jwt_key_is_refused_outside_development():
    key = "changethisjwtsecretkeyinproductionwith32hexchars"
    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT="production", JWT_SECRET_KEY=key)
    assert Settings(ENVIRONMENT="development", JWT_SECRET_KEY=key)


def test_times_are_padded_and_must_differ():
    created = ScheduleCreate(**{**SCHEDULE, "scale_down_time": "9:00"})
    assert created.scale_down_time == "09:00"
    assert not is_in_hibernation_period("9:00", "17:00", "08:00")
    assert not is_in_hibernation_period("08:00", "08:00", "12:00")  # old rows may hold equal times
    with pytest.raises(ValidationError):
        ScheduleCreate(**{**SCHEDULE, "scale_up_time": "00:00"})


async def test_disabled_schedule_is_created_without_scaling(client, admin_user, k8s_mock):
    k8s_mock.is_namespace_allowed.return_value = True
    k8s_mock.get_deployment_replicas.return_value = 2
    response = await client.post("/api/schedules", json={**SCHEDULE, "enabled": False}, headers=auth_headers(admin_user))
    assert response.status_code == 201
    assert response.json()["enabled"] is False
    k8s_mock.scale_down.assert_not_called()


async def test_new_schedule_does_not_reuse_a_stale_replica_count(client, admin_user, k8s_mock):
    k8s_mock.is_namespace_allowed.return_value = True
    headers = auth_headers(admin_user)
    for replicas in (2, 5):
        k8s_mock.get_deployment_replicas.return_value = replicas
        response = await client.post("/api/schedules", json={**SCHEDULE, "enabled": False}, headers=headers)
    assert response.json()["original_replicas"] == 5
