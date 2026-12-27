"""Regression tests for the audit's must-fix findings. Route functions run against a real SQLite database."""

from datetime import datetime
from unittest.mock import MagicMock

import bcrypt
import pytest
from fastapi import HTTPException
from kubernetes.client.rest import ApiException
from sqlalchemy import select

import main
from src.api_keys.services import create_api_key, verify_and_get_user_from_api_key
from src.k8s import argocd
from src.k8s.services import DeploymentNotFoundError, K8sClient
from src.schedules.db import ScheduleDB
from src.schedules.models import Schedule, ScheduleCreate, ScheduleUpdate
from src.schedules.routes import create_schedule, delete_schedule, update_schedule
from src.schedules.services import SchedulerService
from src.shared.auth import auth_simple as auth
from src.shared.database import ApiKeyDB, AsyncSessionLocal, Base, UserDB, engine, init_db
from src.shared.settings import Settings, settings

ADMIN = {"role": "admin", "email": "a@x", "allowed_namespaces": []}
ALWAYS = ("00:00", "23:59")


@pytest.fixture(autouse=True)
async def database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await init_db()


@pytest.fixture
def k8s():
    client = MagicMock()
    client.get_deployment_replicas.return_value = 2
    return client


@pytest.fixture(autouse=True)
def fixed_time(monkeypatch):
    monkeypatch.setattr("src.schedules.services.get_current_time", lambda: datetime(2026, 1, 1, 12, 0))


async def add(k8s, name="d", times=ALWAYS, enabled=True):
    async with AsyncSessionLocal() as db:
        data = ScheduleCreate(
            namespace="n", deployment_name=name, scale_down_time=times[0], scale_up_time=times[1], enabled=enabled
        )
        return await create_schedule(data, MagicMock(), db, ADMIN, k8s)


async def patch(k8s, schedule_id, **changes):
    async with AsyncSessionLocal() as db:
        return await update_schedule(schedule_id, ScheduleUpdate(**changes), MagicMock(), db, ADMIN, k8s)


async def delete(k8s, schedule_id):
    async with AsyncSessionLocal() as db:
        await delete_schedule(schedule_id, MagicMock(), db, ADMIN, k8s)


def test_static_files_stay_inside_folder(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("ok")
    (tmp_path / "secret").write_text("no")
    assert main.static_file(static, "index.html")
    assert main.static_file(static, "../secret") is None
    assert main.static_file(static, str(tmp_path / "secret")) is None


def test_public_jwt_secret_is_refused():
    with pytest.raises(ValueError):
        Settings(JWT_SECRET_KEY="changethisjwtsecretkeyinproductionwith32hexchars", ENVIRONMENT="production")


async def test_refresh_token_works_once_and_can_be_revoked():
    async with AsyncSessionLocal() as db:
        _, token = await auth.create_refresh_token(db, 1)
        assert await auth.verify_and_get_user_from_refresh_token(db, token)
        assert await auth.revoke_refresh_token(db, token)
        assert not await auth.verify_and_get_user_from_refresh_token(db, token)


async def test_api_keys_new_and_old_bcrypt():
    async with AsyncSessionLocal() as db:
        _, key = await create_api_key(db, 1, "new")
        assert await verify_and_get_user_from_api_key(db, key)
        old = "hyb_" + "a" * 64
        db.add(ApiKeyDB(user_id=1, name="old", prefix=old[:12], key_hash=bcrypt.hashpw(old.encode(), bcrypt.gensalt()).decode()))
        await db.commit()
        assert await verify_and_get_user_from_api_key(db, old)
        assert await verify_and_get_user_from_api_key(db, old)  # rehashed
        assert not await verify_and_get_user_from_api_key(db, old[:-1] + "b")


async def test_two_admins_can_restart():
    async with AsyncSessionLocal() as db:
        db.add(UserDB(email="b@x", hashed_password="h", role="admin"))
        await db.commit()
    await init_db()


async def test_one_broken_deployment_does_not_stop_others(k8s):
    for name in "abc":
        await add(k8s, name, enabled=False)
    async with AsyncSessionLocal() as db:
        for row in (await db.execute(select(ScheduleDB))).scalars():
            row.enabled = True
        await db.commit()
    k8s.get_deployment_replicas.side_effect = lambda ns, name: 1 / 0 if name == "a" else 2
    await SchedulerService().check_schedules(k8s_client=k8s, current_time="12:00")
    assert sorted(c.args[1] for c in k8s.scale_down.call_args_list) == ["b", "c"]


async def test_replica_count_is_refreshed_at_each_scale_down(k8s):
    first = await add(k8s)
    await patch(k8s, first.id, enabled=False)
    k8s.scale_up.assert_called_with("n", "d", 2)
    k8s.get_deployment_replicas.return_value = 5
    await patch(k8s, first.id, enabled=True)
    await patch(k8s, first.id, enabled=False)
    k8s.scale_up.assert_called_with("n", "d", 5)


async def test_delete_keeps_deployment_off_while_another_schedule_wants_it(k8s):
    first = await add(k8s)
    second = await add(k8s)
    await delete(k8s, first.id)
    k8s.scale_up.assert_not_called()
    await delete(k8s, second.id)
    k8s.scale_up.assert_called_once_with("n", "d", 2)


async def test_failed_restore_is_kept_and_retried(k8s):
    schedule = await add(k8s)
    k8s.scale_up.side_effect = Exception("403")
    with pytest.raises(HTTPException) as error:
        await delete(k8s, schedule.id)
    assert error.value.status_code == 502
    k8s.scale_up.side_effect = None
    k8s.scale_up.reset_mock()
    await SchedulerService().check_schedules(k8s_client=k8s, current_time="12:00")
    k8s.scale_up.assert_called_once_with("n", "d", 2)


async def test_schedule_of_removed_deployment_can_be_deleted(k8s):
    schedule = await add(k8s)
    k8s.scale_up.side_effect = DeploymentNotFoundError("gone")
    await delete(k8s, schedule.id)


async def test_bad_times(k8s):
    with pytest.raises(ValueError):
        ScheduleUpdate(scale_down_time="9:00")
    schedule = await add(k8s)
    with pytest.raises(HTTPException) as error:
        await patch(k8s, schedule.id, scale_up_time="00:00")
    assert error.value.status_code == 422
    # An old row with equal times can still be disabled
    async with AsyncSessionLocal() as db:
        row = await db.get(ScheduleDB, schedule.id)
        row.scale_up_time = row.scale_down_time
        await db.commit()
    assert (await patch(k8s, schedule.id, enabled=False)).enabled is False
    # A row saved by an older version must still be listable
    schedule.scale_down_time = schedule.scale_up_time = "9:00"
    Schedule.model_validate(schedule, from_attributes=True)


async def test_disabled_on_create_does_not_scale(k8s):
    assert (await add(k8s, enabled=False)).enabled is False
    k8s.scale_down.assert_not_called()


def flux_client(monkeypatch, annotations):
    """A client whose deployment keeps annotations the way Kubernetes merges a patch."""
    monkeypatch.setattr(settings, "FLUXCD_OPTION", True)
    client = K8sClient.__new__(K8sClient)
    client._K8sClient__logger = MagicMock()
    client.apps_v1 = MagicMock()
    client.apps_v1.read_namespaced_deployment.return_value.metadata.annotations = annotations

    def merge(**call):
        for key, value in call["body"]["metadata"]["annotations"].items():
            annotations.pop(key, None) if value is None else annotations.update({key: value})

    client.apps_v1.patch_namespaced_deployment.side_effect = merge
    return client


def test_flux_pause_is_added_then_removed(monkeypatch):
    annotations = {}
    client = flux_client(monkeypatch, annotations)
    client.scale_down("n", "d")
    assert annotations[K8sClient.FLUXCD_ANNOTATION_KEY] == "disabled"
    client.scale_up("n", "d", 2)
    assert annotations == {}


def test_a_pause_set_by_the_user_is_kept(monkeypatch):
    annotations = {K8sClient.FLUXCD_ANNOTATION_KEY: "disabled"}
    client = flux_client(monkeypatch, annotations)
    client.scale_down("n", "d")
    client.scale_up("n", "d", 2)
    assert annotations == {K8sClient.FLUXCD_ANNOTATION_KEY: "disabled"}


def test_failed_scale_down_does_not_leave_gitops_paused(monkeypatch):
    annotations = {}
    client = flux_client(monkeypatch, annotations)
    client.apps_v1.patch_namespaced_deployment_scale.side_effect = RuntimeError("boom")
    with pytest.raises(Exception, match="boom"):
        client.scale_down("n", "d")
    assert annotations == {}


class FakeArgo:
    """One Application whose annotations change the way a merge patch changes them."""

    def __init__(self, annotations):
        self.app = {"metadata": {"name": "shop", "annotations": annotations}}

    def get_namespaced_custom_object(self, name, **_):
        assert name == "shop"
        return self.app

    def list_namespaced_custom_object(self, **_):
        return {"items": [self.app]}

    def patch_namespaced_custom_object(self, body, **_):
        annotations = self.app["metadata"]["annotations"]
        for key, value in body["metadata"]["annotations"].items():
            annotations.pop(key, None) if value is None else annotations.update({key: value})


def argo_client(monkeypatch, annotations, tracked=True):
    monkeypatch.setattr(settings, "ARGOCD_OPTION", True)
    client = K8sClient.__new__(K8sClient)
    client._K8sClient__logger = MagicMock()
    client.apps_v1 = MagicMock()
    client.custom_api = FakeArgo(annotations)

    def deployment(name, namespace, **_):
        found = MagicMock()
        found.metadata.annotations = {argocd.TRACKING_KEY: f"shop:apps/Deployment:{namespace}/{name}"} if tracked else {}
        found.metadata.labels = {} if tracked else {argocd.INSTANCE_LABEL: "shop"}
        return found

    client.apps_v1.read_namespaced_deployment.side_effect = deployment
    return client


def test_argocd_stays_paused_until_every_deployment_is_back(monkeypatch):
    annotations = {}
    client = argo_client(monkeypatch, annotations)
    client.scale_down("n", "web")
    client.scale_down("n", "api")
    client.scale_up("n", "web", 1)
    assert annotations[argocd.SKIP_KEY] == "true"
    client.scale_up("n", "api", 1)
    assert annotations == {}


def test_argocd_pause_set_by_the_user_is_kept(monkeypatch):
    annotations = {argocd.SKIP_KEY: "true"}
    client = argo_client(monkeypatch, annotations)
    client.scale_down("n", "web")
    client.scale_up("n", "web", 1)
    assert annotations == {argocd.SKIP_KEY: "true"}


def test_argocd_is_resumed_when_the_deployment_was_deleted_while_off(monkeypatch):
    annotations = {}
    client = argo_client(monkeypatch, annotations)
    client.scale_down("n", "web")
    client.apps_v1.patch_namespaced_deployment_scale.side_effect = ApiException(status=404)
    with pytest.raises(DeploymentNotFoundError):
        client.scale_up("n", "web", 1)
    assert annotations == {}


def test_failed_scale_down_only_releases_its_own_argocd_entry(monkeypatch):
    annotations = {}
    client = argo_client(monkeypatch, annotations)
    client.scale_down("n", "web")
    client.apps_v1.patch_namespaced_deployment_scale.side_effect = RuntimeError("boom")
    with pytest.raises(Exception, match="boom"):
        client.scale_down("n", "api")
    assert annotations == {argocd.SKIP_KEY: "true", argocd.MARKER_KEY: '["n/web"]'}


def test_helm_instance_label_alone_does_not_pause_an_application(monkeypatch):
    annotations = {}
    client = argo_client(monkeypatch, annotations, tracked=False)
    client.scale_down("n", "web")
    assert annotations == {}
    client.custom_api.app["status"] = {"resources": [{"group": "apps", "kind": "Deployment", "namespace": "n", "name": "web"}]}
    client.scale_down("n", "web")
    assert annotations[argocd.SKIP_KEY] == "true"
