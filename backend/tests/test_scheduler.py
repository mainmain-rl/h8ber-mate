"""
Tests for the SchedulerService class.
"""

import asyncio
import threading
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.schedules.db import ScheduleDB
from src.schedules.services import SchedulerService, is_in_hibernation_period
from tests.conftest import auth_headers


@pytest.fixture
def mock_db_session():
    """Mock database session fixture."""
    mock_session = AsyncMock()
    return mock_session


@pytest.fixture
def scheduler_service():
    """Create a SchedulerService instance for testing."""
    service = SchedulerService()
    return service


def test_scheduler_initialization():
    """Test that the scheduler initializes correctly."""
    service = SchedulerService()
    assert not service.is_running
    assert service.scheduler is not None


def test_is_in_hibernation_period_same_day():
    """Test is_in_hibernation_period for same-day periods."""
    # Same-day hibernation (e.g., lunch 13:00-14:00)
    assert is_in_hibernation_period("13:00", "14:00", "13:30") is True
    assert is_in_hibernation_period("13:00", "14:00", "12:59") is False
    assert is_in_hibernation_period("13:00", "14:00", "14:00") is False
    assert is_in_hibernation_period("13:00", "14:00", "14:01") is False


def test_is_in_hibernation_period_overnight():
    """Test is_in_hibernation_period for overnight periods."""
    # Overnight hibernation (e.g., night 20:00-08:00)
    assert is_in_hibernation_period("20:00", "08:00", "21:30") is True
    assert is_in_hibernation_period("20:00", "08:00", "23:59") is True
    assert is_in_hibernation_period("20:00", "08:00", "00:15") is True
    assert is_in_hibernation_period("20:00", "08:00", "07:59") is True
    assert is_in_hibernation_period("20:00", "08:00", "08:00") is False
    assert is_in_hibernation_period("20:00", "08:00", "09:30") is False
    assert is_in_hibernation_period("20:00", "08:00", "19:59") is False


@pytest.mark.asyncio
async def test_process_deployment_scale_down(mock_db_session, scheduler_service):
    """Test processing a deployment that should scale down."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.scale_down = MagicMock()

    # Two schedules for same deployment (night + lunch)
    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
    )
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=True,
    )

    mock_k8s_client.get_deployment_replicas.return_value = 3

    # Test scale down triggered by first schedule (night)
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "22:00", mock_k8s_client)

    mock_k8s_client.scale_down.assert_called_once_with("test-ns", "test-deployment")
    # Primary schedule (first with original_replicas or first) should be updated
    assert schedule1.is_scaled_down is True
    assert schedule1.original_replicas == 3


@pytest.mark.asyncio
async def test_process_deployment_scale_down_lunch(mock_db_session, scheduler_service):
    """Test processing a deployment that should scale down due to lunch schedule."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.scale_down = MagicMock()

    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
    )
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=True,
    )

    mock_k8s_client.get_deployment_replicas.return_value = 5

    # Test scale down triggered by second schedule (lunch)
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "13:30", mock_k8s_client)

    mock_k8s_client.scale_down.assert_called_once_with("test-ns", "test-deployment")
    assert schedule1.is_scaled_down is True
    assert schedule1.original_replicas == 5


@pytest.mark.asyncio
async def test_process_deployment_scale_up(mock_db_session, scheduler_service):
    """Test processing a deployment that should scale up when no schedule is in hibernation."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.scale_up = MagicMock()

    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        is_scaled_down=True,
        original_replicas=3,
    )
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=True,
        is_scaled_down=True,
        original_replicas=3,
    )

    # Test scale up - no schedule in hibernation at 10:00
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "10:00", mock_k8s_client)

    mock_k8s_client.scale_up.assert_called_once_with("test-ns", "test-deployment", 3)
    assert schedule1.is_scaled_down is False


@pytest.mark.asyncio
async def test_process_deployment_no_action(mock_db_session, scheduler_service):
    """Test processing a deployment when no action should be taken."""
    mock_k8s_client = MagicMock()

    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        is_scaled_down=False,
    )
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=True,
        is_scaled_down=False,
    )

    # Test no action - not in any hibernation period
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "18:00", mock_k8s_client)

    assert not mock_k8s_client.scale_down.called
    assert not mock_k8s_client.scale_up.called


@pytest.mark.asyncio
async def test_process_deployment_disabled_schedule_ignored(mock_db_session, scheduler_service):
    """Test that disabled schedules don't trigger scaling."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.scale_down = MagicMock()

    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
    )
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=False,  # Disabled
    )

    mock_k8s_client.get_deployment_replicas.return_value = 2

    # Lunch schedule is disabled, night schedule not in hibernation at 13:30
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "13:30", mock_k8s_client)

    # Should not scale down because only disabled schedule is in hibernation
    assert not mock_k8s_client.scale_down.called


@pytest.mark.asyncio
async def test_process_deployment_already_scaled_down(mock_db_session, scheduler_service):
    """Test processing a deployment that's already scaled down."""
    mock_k8s_client = MagicMock()

    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        is_scaled_down=True,
        original_replicas=3,
    )
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=True,
        is_scaled_down=True,
        original_replicas=3,
    )

    # Already scaled down, should not scale again
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "22:00", mock_k8s_client)

    assert not mock_k8s_client.scale_down.called
    assert not mock_k8s_client.scale_up.called


def night(name: str, **overrides) -> ScheduleDB:
    values = {"namespace": "ns", "scale_down_time": "22:00", "scale_up_time": "08:00", "enabled": True, "original_replicas": 3}
    return ScheduleDB(deployment_name=name, **{**values, **overrides})


@pytest.fixture
def cluster(monkeypatch, session_factory):
    """Fake cluster: replicas by deployment name, with the scheduler using the test database."""
    monkeypatch.setattr("src.schedules.services.AsyncSessionLocal", session_factory)
    replicas = {}
    k8s = MagicMock(replicas=replicas)
    k8s.get_deployment_replicas.side_effect = lambda ns, name: replicas[name]
    k8s.scale_down.side_effect = lambda ns, name: replicas.update({name: 0})
    k8s.scale_up.side_effect = lambda ns, name, count: replicas.update({name: count})
    return k8s


async def test_check_schedules_scales_each_deployment(cluster, db_session, scheduler_service):
    db_session.add_all(
        [
            night("web"),
            night("web", scale_down_time="13:00", scale_up_time="14:00"),
            night("other", scale_down_time="15:00", scale_up_time="16:00"),
            night("disabled", enabled=False),
        ]
    )
    await db_session.commit()
    cluster.replicas.update(web=8, other=2, disabled=2)

    await scheduler_service.check_schedules(cluster, "22:00")
    assert cluster.replicas == {"web": 0, "other": 2, "disabled": 2}

    await scheduler_service.check_schedules(cluster, "10:00")
    assert cluster.replicas == {"web": 8, "other": 2, "disabled": 2}


async def test_one_failing_deployment_does_not_affect_the_others(cluster, db_session, scheduler_service):
    db_session.add_all([night("broken"), night("web")])
    await db_session.commit()
    cluster.replicas.update(web=8)  # reading "broken" fails

    await scheduler_service.check_schedules(cluster, "22:00")
    await scheduler_service.check_schedules(cluster, "10:00")

    cluster.scale_up.assert_called_once_with("ns", "web", 8)


async def test_size_is_saved_before_scaling_down(cluster, db_session, scheduler_service, session_factory, monkeypatch):
    """The app dies right after the scale-down: the size must already be in the database."""
    db_session.add(night("web"))
    await db_session.commit()
    cluster.replicas.update(web=8)

    with monkeypatch.context() as patched:
        patched.setattr("src.schedules.services.get_current_time", MagicMock(side_effect=RuntimeError("killed")))
        await scheduler_service.check_schedules(cluster, "22:00")
    assert cluster.replicas["web"] == 0

    await scheduler_service.check_schedules(cluster, "22:01")
    await scheduler_service.check_schedules(cluster, "10:00")
    assert cluster.replicas["web"] == 8


async def test_missing_namespace_label_blocks_scale_down_but_not_scale_up(cluster, db_session, scheduler_service):
    db_session.add_all([night("web"), night("off", is_scaled_down=True)])
    await db_session.commit()
    cluster.replicas.update(web=8, off=0)
    cluster.is_namespace_allowed.return_value = False

    await scheduler_service.check_schedules(cluster, "22:00")
    assert cluster.replicas == {"web": 8, "off": 0}

    await scheduler_service.check_schedules(cluster, "10:00")
    assert cluster.replicas == {"web": 8, "off": 3}


async def test_schedule_deleted_during_a_run_leaves_the_deployment_on(
    cluster, client, db_session, admin_user, k8s_mock, scheduler_service
):
    """The delete waits for the timer, then sees the deployment is off and turns it back on."""
    schedule = night("web", scale_down_time="00:00", scale_up_time="23:59")
    db_session.add(schedule)
    await db_session.commit()
    cluster.replicas.update(web=8)
    k8s_mock.scale_up.side_effect = cluster.scale_up.side_effect
    started = threading.Event()

    def slow_scale_down(ns, name):
        started.set()
        time.sleep(0.3)
        cluster.replicas[name] = 0

    cluster.scale_down.side_effect = slow_scale_down
    run = asyncio.create_task(scheduler_service.check_schedules(cluster, "12:00"))
    await asyncio.to_thread(started.wait, 5)
    response = await client.delete(f"/api/schedules/{schedule.id}", headers=auth_headers(admin_user))
    await run

    assert response.status_code == 204
    assert cluster.replicas["web"] == 8


@pytest.mark.asyncio
async def test_process_deployment_shared_state(mock_db_session, scheduler_service):
    """Test that deployment state is shared across schedule rows."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.scale_down = MagicMock()

    # First schedule created - gets original_replicas
    schedule1 = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        original_replicas=3,  # Already has state
        is_scaled_down=False,
    )
    # Second schedule created later - no state yet
    schedule2 = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="13:00",
        scale_up_time="14:00",
        enabled=True,
        original_replicas=None,
        is_scaled_down=False,
    )

    mock_k8s_client.get_deployment_replicas.return_value = 5

    # Process - schedule1 is primary (has original_replicas)
    await scheduler_service.process_deployment(mock_db_session, [schedule1, schedule2], "22:00", mock_k8s_client)

    mock_k8s_client.scale_down.assert_called_once_with("test-ns", "test-deployment")
    # Both rows should reflect the shared deployment state.
    assert schedule1.is_scaled_down is True
    # The live replica count (5) is recorded so it can be restored, and mirrored on every row.
    assert schedule1.original_replicas == 5
    assert schedule2.is_scaled_down is True
    assert schedule2.original_replicas == 5


@pytest.mark.asyncio
async def test_process_deployment_preserves_zero_replica_baseline(mock_db_session, scheduler_service):
    mock_k8s_client = MagicMock()
    schedule = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        original_replicas=0,
        is_scaled_down=True,
    )

    await scheduler_service.process_deployment(mock_db_session, [schedule], "10:00", mock_k8s_client)

    mock_k8s_client.scale_up.assert_called_once_with("test-ns", "test-deployment", 0)
    assert schedule.is_scaled_down is False
    assert schedule.original_replicas == 0


@pytest.mark.asyncio
async def test_process_deployment_syncs_state_when_disabled_schedule_holds_it(mock_db_session, scheduler_service):
    mock_k8s_client = MagicMock()
    disabled_state_schedule = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=False,
        original_replicas=3,
        is_scaled_down=True,
    )
    active_schedule = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        original_replicas=3,
        is_scaled_down=False,
    )

    await scheduler_service.process_deployment(
        mock_db_session,
        [disabled_state_schedule, active_schedule],
        "22:30",
        mock_k8s_client,
    )

    mock_k8s_client.scale_up.assert_not_called()
    assert disabled_state_schedule.is_scaled_down is True
    assert active_schedule.is_scaled_down is True


@pytest.mark.asyncio
async def test_process_deployment_stays_down_when_schedule_windows_overlap(mock_db_session, scheduler_service):
    mock_k8s_client = MagicMock()
    night_schedule = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        original_replicas=3,
        is_scaled_down=True,
    )
    morning_schedule = ScheduleDB(
        id=2,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="07:00",
        scale_up_time="09:00",
        enabled=True,
        original_replicas=3,
        is_scaled_down=False,
    )

    await scheduler_service.process_deployment(
        mock_db_session,
        [night_schedule, morning_schedule],
        "08:00",
        mock_k8s_client,
    )

    mock_k8s_client.scale_up.assert_not_called()
    assert night_schedule.is_scaled_down is True
    assert morning_schedule.is_scaled_down is True


@pytest.mark.asyncio
async def test_process_deployment_refreshes_replicas_on_each_scale_down(mock_db_session, scheduler_service):
    """A deployment resized between two hibernations must be restored to its latest size."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.get_deployment_replicas.return_value = 5
    schedule = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        original_replicas=2,  # size recorded when the schedule was created
        is_scaled_down=False,
    )

    await scheduler_service.process_deployment(mock_db_session, [schedule], "23:00", mock_k8s_client)
    assert schedule.original_replicas == 5

    await scheduler_service.process_deployment(mock_db_session, [schedule], "09:00", mock_k8s_client)
    mock_k8s_client.scale_up.assert_called_once_with("test-ns", "test-deployment", 5)


@pytest.mark.asyncio
async def test_process_deployment_keeps_known_replicas_when_already_at_zero(mock_db_session, scheduler_service):
    """If the deployment is already at 0 when hibernation starts, keep the last known size."""
    mock_k8s_client = MagicMock()
    mock_k8s_client.get_deployment_replicas.return_value = 0
    schedule = ScheduleDB(
        id=1,
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time="22:00",
        scale_up_time="08:00",
        enabled=True,
        original_replicas=3,
        is_scaled_down=False,
    )

    await scheduler_service.process_deployment(mock_db_session, [schedule], "23:00", mock_k8s_client)

    assert schedule.is_scaled_down is True
    assert schedule.original_replicas == 3


def test_scheduler_start_and_stop_are_idempotent():
    """Starting or stopping twice only touches APScheduler once."""
    service = SchedulerService()
    service.scheduler = MagicMock()

    service.start()
    service.start()
    assert service.is_running is True
    service.scheduler.add_job.assert_called_once()
    service.scheduler.start.assert_called_once()

    service.stop()
    service.stop()
    assert service.is_running is False
    service.scheduler.shutdown.assert_called_once()


def test_get_scheduler_is_a_singleton(monkeypatch):
    from src.schedules import services

    monkeypatch.setattr(services, "scheduler_service", None)
    assert services.get_scheduler() is services.get_scheduler()


async def test_check_schedules_survives_a_database_failure(monkeypatch, scheduler_service):
    monkeypatch.setattr("src.schedules.services.AsyncSessionLocal", MagicMock(side_effect=RuntimeError("db down")))
    k8s_factory = MagicMock()
    monkeypatch.setattr("src.schedules.services.K8sClient", k8s_factory)

    await scheduler_service.check_schedules()

    k8s_factory.assert_called_once()
