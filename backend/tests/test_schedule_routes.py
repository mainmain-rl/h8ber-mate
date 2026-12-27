"""Route-level regression tests for schedules sharing a deployment."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.requests import Request

from src.schedules.db import ScheduleDB
from src.schedules.models import ScheduleCreate, ScheduleUpdate
from src.schedules.routes import create_schedule, delete_schedule, update_schedule


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(ScheduleDB.__table__.create)

    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session

    await engine.dispose()


def make_request(method: str, path: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": method,
            "path": path,
            "headers": [],
            "query_string": b"",
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
            "scheme": "http",
        }
    )


async def add_scaled_down_schedules(db_session: AsyncSession) -> None:
    db_session.add_all(
        [
            ScheduleDB(
                id=1,
                namespace="test-ns",
                deployment_name="test-deployment",
                scale_down_time="00:00",
                scale_up_time="23:59",
                enabled=True,
                original_replicas=3,
                is_scaled_down=True,
            ),
            ScheduleDB(
                id=2,
                namespace="test-ns",
                deployment_name="test-deployment",
                scale_down_time="00:00",
                scale_up_time="23:59",
                enabled=True,
                original_replicas=3,
                is_scaled_down=False,
            ),
        ]
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_create_schedule_allows_multiple_schedules_for_one_deployment(db_session):
    k8s_client = MagicMock()
    k8s_client.is_namespace_allowed.return_value = True
    k8s_client.get_deployment_replicas.return_value = 3
    current_user = {"email": "admin@example.com", "role": "admin", "allowed_namespaces": []}
    fixed_now = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)

    with (
        patch("src.schedules.routes.datetime") as datetime_mock,
        patch("src.schedules.routes.log_action", new_callable=AsyncMock),
    ):
        datetime_mock.now.return_value = fixed_now

        for scale_down_time, scale_up_time in (("22:00", "08:00"), ("13:00", "14:00")):
            await create_schedule(
                ScheduleCreate(
                    namespace="test-ns",
                    deployment_name="test-deployment",
                    scale_down_time=scale_down_time,
                    scale_up_time=scale_up_time,
                ),
                make_request("POST", "/api/schedules"),
                db_session,
                current_user,
                k8s_client,
            )

    schedules = (await db_session.execute(select(ScheduleDB).order_by(ScheduleDB.id))).scalars().all()
    assert len(schedules) == 2
    assert [schedule.deployment_name for schedule in schedules] == ["test-deployment", "test-deployment"]
    k8s_client.scale_down.assert_not_called()


@pytest.mark.asyncio
async def test_disabling_schedule_keeps_deployment_down_for_another_active_schedule(db_session):
    await add_scaled_down_schedules(db_session)
    k8s_client = MagicMock()
    current_user = {"email": "admin@example.com", "role": "admin", "allowed_namespaces": []}
    fixed_now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    with (
        patch("src.schedules.routes.datetime") as datetime_mock,
        patch("src.schedules.routes.log_action", new_callable=AsyncMock),
    ):
        datetime_mock.now.return_value = fixed_now

        await update_schedule(
            1,
            ScheduleUpdate(enabled=False),
            make_request("PATCH", "/api/schedules/1"),
            db_session,
            current_user,
            k8s_client,
        )

    k8s_client.scale_deployment.assert_not_called()
    remaining = await db_session.get(ScheduleDB, 2)
    assert remaining is not None
    assert remaining.enabled is True
    assert remaining.is_scaled_down is True


@pytest.mark.asyncio
async def test_disabling_last_active_schedule_restores_deployment(db_session):
    await add_scaled_down_schedules(db_session)
    remaining = await db_session.get(ScheduleDB, 2)
    assert remaining is not None
    remaining.enabled = False
    await db_session.commit()
    k8s_client = MagicMock()
    current_user = {"email": "admin@example.com", "role": "admin", "allowed_namespaces": []}
    fixed_now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    with (
        patch("src.schedules.routes.datetime") as datetime_mock,
        patch("src.schedules.routes.log_action", new_callable=AsyncMock),
    ):
        datetime_mock.now.return_value = fixed_now

        await update_schedule(
            1,
            ScheduleUpdate(enabled=False),
            make_request("PATCH", "/api/schedules/1"),
            db_session,
            current_user,
            k8s_client,
        )

    k8s_client.scale_deployment.assert_called_once_with("test-ns", "test-deployment", 3)
    assert remaining.is_scaled_down is False


@pytest.mark.asyncio
async def test_deleting_schedule_keeps_deployment_down_for_another_active_schedule(db_session):
    await add_scaled_down_schedules(db_session)
    k8s_client = MagicMock()
    current_user = {"email": "admin@example.com", "role": "admin", "allowed_namespaces": []}

    with patch("src.schedules.routes.log_action", new_callable=AsyncMock):
        await delete_schedule(
            1,
            make_request("DELETE", "/api/schedules/1"),
            db_session,
            current_user,
            k8s_client,
        )

    k8s_client.scale_deployment.assert_not_called()
    remaining = await db_session.get(ScheduleDB, 2)
    assert remaining is not None
    assert remaining.enabled is True
    assert remaining.is_scaled_down is True


@pytest.mark.asyncio
async def test_enabling_schedule_in_its_window_records_latest_replica_count(db_session):
    """The deployment was resized after the schedule was created: restore the latest size, not the old one."""
    db_session.add(
        ScheduleDB(
            id=1,
            namespace="test-ns",
            deployment_name="test-deployment",
            scale_down_time="00:00",
            scale_up_time="23:59",
            enabled=False,
            original_replicas=2,
            is_scaled_down=False,
        )
    )
    await db_session.commit()
    k8s_client = MagicMock()
    k8s_client.get_deployment_replicas.return_value = 5
    current_user = {"email": "admin@example.com", "role": "admin", "allowed_namespaces": []}
    fixed_now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    with (
        patch("src.schedules.routes.datetime") as datetime_mock,
        patch("src.schedules.routes.log_action", new_callable=AsyncMock),
    ):
        datetime_mock.now.return_value = fixed_now

        await update_schedule(
            1,
            ScheduleUpdate(enabled=True),
            make_request("PATCH", "/api/schedules/1"),
            db_session,
            current_user,
            k8s_client,
        )

    k8s_client.scale_down.assert_called_once_with("test-ns", "test-deployment")
    schedule = await db_session.get(ScheduleDB, 1)
    assert schedule.is_scaled_down is True
    assert schedule.original_replicas == 5
