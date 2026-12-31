"""Scheduler services."""

import asyncio
import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.k8s.services import K8sClient
from src.schedules.db import ScheduleDB
from src.shared.database import AsyncSessionLocal, get_current_time
from src.shared.settings import settings

logger = logging.getLogger(__name__)

# The timer and the routes read the state, call Kubernetes, then write the state: one at a time.
# shortcut: one lock for all deployments of this process, use one per deployment if routes wait too long
scaling_lock = asyncio.Lock()


async def hold_scaling_lock():
    """Route dependency: taken before the route reads the database."""
    async with scaling_lock:
        yield


def is_in_hibernation_period(scale_down_time: str, scale_up_time: str, current_time: str) -> bool:
    """Check if current time is within the hibernation period (scale-down to scale-up)

    Args:
        scale_down_time: Time when deployment scales down (HH:MM format)
        scale_up_time: Time when deployment scales up (HH:MM format)
        current_time: Current time to check (HH:MM format)

    Returns:
        True if current time is in hibernation period, False otherwise

    Examples:
        - scale_down=19:00, scale_up=08:00, current=22:00 -> True (overnight period)
        - scale_down=19:00, scale_up=08:00, current=10:00 -> False
        - scale_down=13:00, scale_up=14:00, current=13:30 -> True (same day period)
    """

    # Parse time strings to comparable integers (HHMM format)
    def time_to_int(time_str: str) -> int:
        hours, minutes = map(int, time_str.split(":"))
        return hours * 100 + minutes

    down = time_to_int(scale_down_time)
    up = time_to_int(scale_up_time)
    current = time_to_int(current_time)

    # Check if period crosses midnight (e.g., 19:00 to 08:00)
    if down > up:
        # Hibernation period crosses midnight
        # We're in hibernation if: current >= down OR current < up
        return current >= down or current < up
    else:
        # Hibernation period is same day (e.g., 13:00 to 14:00)
        # We're in hibernation if: down <= current < up
        return down <= current < up


async def get_deployment_schedules(db: AsyncSession, namespace: str, deployment_name: str) -> list[ScheduleDB]:
    """All schedules of a deployment, disabled ones too: they hold the shared state."""
    result = await db.execute(
        select(ScheduleDB)
        .where(ScheduleDB.namespace == namespace, ScheduleDB.deployment_name == deployment_name)
        .order_by(ScheduleDB.id)
    )
    return list(result.scalars().all())


def get_deployment_state(schedules: list[ScheduleDB]) -> tuple[int | None, bool, datetime | None]:
    """The state shared by the schedules of a deployment: original_replicas, is_scaled_down, last_scaled_at."""
    original_replicas = next((s.original_replicas for s in schedules if s.original_replicas is not None), None)
    last_scaled_at = next((s.last_scaled_at for s in schedules if s.last_scaled_at is not None), None)
    return original_replicas, any(s.is_scaled_down for s in schedules), last_scaled_at


def set_deployment_state(
    schedules: list[ScheduleDB],
    original_replicas: int | None,
    is_scaled_down: bool,
    last_scaled_at: datetime | None,
) -> None:
    for schedule in schedules:
        schedule.original_replicas = original_replicas
        schedule.is_scaled_down = is_scaled_down
        schedule.last_scaled_at = last_scaled_at


def has_active_schedule(schedules: list[ScheduleDB], current_time: str) -> bool:
    """Does an enabled schedule want the deployment off now?"""
    return any(s.enabled and is_in_hibernation_period(s.scale_down_time, s.scale_up_time, current_time) for s in schedules)


async def hibernate(db: AsyncSession, schedules: list[ScheduleDB], k8s: K8sClient) -> None:
    """Turn a deployment off. The caller commits the new state."""
    namespace, name = schedules[0].namespace, schedules[0].deployment_name

    if not await run_in_threadpool(
        k8s.is_namespace_allowed, namespace, settings.labels.NAMESPACE_LABEL_KEY, settings.labels.NAMESPACE_LABEL_VALUE
    ):
        logger.info(f"{namespace}/{name} not scaled down: the namespace label is missing or could not be read")
        return

    current_replicas = await run_in_threadpool(k8s.get_deployment_replicas, namespace, name)
    original_replicas, _, last_scaled_at = get_deployment_state(schedules)
    # Already at 0 (e.g. scaled down by hand): keep the last known size
    if original_replicas is None or current_replicas > 0:
        original_replicas = current_replicas

    # Saved before scaling: once the deployment is at 0, its size exists nowhere else
    set_deployment_state(schedules, original_replicas, False, last_scaled_at)
    await db.commit()

    await run_in_threadpool(k8s.scale_down, namespace, name)
    set_deployment_state(schedules, original_replicas, True, get_current_time())
    logger.info(f"Scaled down {namespace}/{name} from {current_replicas} to 0 replicas")


async def wake_up(schedules: list[ScheduleDB], k8s: K8sClient) -> None:
    """Turn a deployment back on. The caller commits the new state."""
    namespace, name = schedules[0].namespace, schedules[0].deployment_name
    original_replicas, _, _ = get_deployment_state(schedules)
    if original_replicas is None:
        original_replicas = 1

    await run_in_threadpool(k8s.scale_up, namespace, name, original_replicas)
    set_deployment_state(schedules, original_replicas, False, get_current_time())
    logger.info(f"Scaled up {namespace}/{name} to {original_replicas} replicas")


class SchedulerService:
    """Service to manage scheduled scaling operations"""

    def __init__(self):
        self.scheduler = AsyncIOScheduler(timezone=settings.TIMEZONE)
        self.is_running = False

    def start(self):
        """Start the scheduler"""
        if not self.is_running:
            # Add job to check schedules every minute at second 0
            self.scheduler.add_job(self.check_schedules, "cron", second="0", id="check_schedules")
            self.scheduler.start()
            self.is_running = True
            logger.info(f"Scheduler started with timezone: {settings.TIMEZONE}")

    def stop(self):
        """Stop the scheduler"""
        if self.is_running:
            self.scheduler.shutdown()
            self.is_running = False
            logger.debug("Scheduler stopped")

    async def check_schedules(self, k8s_client: K8sClient | None = None, current_time: str | None = None):
        """Check all schedules and perform scaling if needed.

        Args:
            k8s_client: Optional K8s client for testing. If not provided, creates own client.
            current_time: Optional current time string (HH:MM) for testing. If not provided, uses actual time.
        """
        logger.debug("Checking schedules...")

        try:
            if k8s_client is None:
                k8s_client = K8sClient()
            if current_time is None:
                current_time = get_current_time().strftime("%H:%M")

            async with AsyncSessionLocal() as db:
                result = await db.execute(select(ScheduleDB.namespace, ScheduleDB.deployment_name).distinct())
                deployments = result.all()
        except Exception as e:
            logger.error(f"Error checking schedules: {e}")
            return

        for namespace, deployment_name in deployments:
            # One session each: a failure must not lose the state of the others
            try:
                async with scaling_lock, AsyncSessionLocal() as db:
                    schedules = await get_deployment_schedules(db, namespace, deployment_name)
                    if schedules:  # may have been deleted since the list was read
                        await self.process_deployment(db, schedules, current_time, k8s_client)
                        await db.commit()
            except Exception as e:
                logger.error(f"Error processing deployment {namespace}/{deployment_name}: {e}")

    async def process_deployment(
        self,
        db: AsyncSession,
        schedules: list[ScheduleDB],
        current_time: str,
        k8s_client: K8sClient,
    ):
        """Process all schedules for a single deployment.

        Scale down if ANY ENABLED schedule is in hibernation period.
        Scale up only if NO ENABLED schedule is in hibernation period.
        """
        state = get_deployment_state(schedules)
        set_deployment_state(schedules, *state)
        is_scaled_down = state[1]
        wanted_off = has_active_schedule(schedules, current_time)

        if wanted_off and not is_scaled_down:
            await hibernate(db, schedules, k8s_client)
        elif not wanted_off and is_scaled_down:
            await wake_up(schedules, k8s_client)


# Global scheduler instance
scheduler_service: SchedulerService | None = None


def get_scheduler() -> SchedulerService:
    """Get or create scheduler instance"""
    global scheduler_service
    if scheduler_service is None:
        scheduler_service = SchedulerService()
    return scheduler_service
