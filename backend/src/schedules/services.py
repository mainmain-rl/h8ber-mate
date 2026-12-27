"""Scheduler services."""

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.k8s.services import K8sClient
from src.schedules.db import ScheduleDB
from src.schedules.utils import is_in_hibernation_period
from src.shared.database import AsyncSessionLocal
from src.shared.settings import settings
from src.shared.time import get_current_time

logger = logging.getLogger(__name__)


# The scheduler and the API routes must not scale at the same time.
# shortcut: one lock for all deployments in one process, per-deployment or database locks if we run several pods.
_scaling_lock = asyncio.Lock()


class SchedulerService:
    """Service to manage scheduled scaling operations"""

    def __init__(self):
        # APScheduler timezone is set at init. The cron job runs every minute
        # so the exact timezone doesn't affect frequency. We use get_current_time()
        # for all schedule evaluations which reads settings.TIMEZONE dynamically.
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

    def reload_timezone(self):
        """Restart scheduler with new timezone from settings.
        Call this if TIMEZONE setting changes at runtime.
        """
        if self.is_running:
            logger.info(f"Reloading scheduler timezone from {self.scheduler.timezone} to {settings.TIMEZONE}")
            self.scheduler.shutdown()
            self.scheduler = AsyncIOScheduler(timezone=settings.TIMEZONE)
            self.scheduler.add_job(self.check_schedules, "cron", second="0", id="check_schedules")
            self.scheduler.start()
            logger.info(f"Scheduler restarted with timezone: {settings.TIMEZONE}")

    async def check_schedules(self, k8s_client: K8sClient | None = None, current_time: str | None = None):
        """Bring every deployment that has an active schedule, or is still off, to its wanted state."""
        logger.debug("Checking schedules...")
        try:
            if k8s_client is None:
                k8s_client = K8sClient()
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(ScheduleDB.namespace, ScheduleDB.deployment_name)
                    .where(or_(ScheduleDB.enabled, ScheduleDB.is_scaled_down))
                    .distinct()
                )
                deployments = result.all()
        except Exception as e:
            logger.error(f"Error checking schedules: {e}")
            return

        for namespace, deployment_name in deployments:
            try:
                await self.reconcile(namespace, deployment_name, k8s_client, current_time)
            except Exception as e:
                logger.error(f"Error processing deployment {namespace}/{deployment_name}: {e}")

    async def reconcile(self, namespace: str, deployment_name: str, k8s_client: K8sClient, current_time: str | None = None):
        """Apply all schedules of one deployment, in its own database session."""
        async with _scaling_lock, AsyncSessionLocal() as db:
            result = await db.execute(
                select(ScheduleDB)
                .where(ScheduleDB.namespace == namespace, ScheduleDB.deployment_name == deployment_name)
                .order_by(ScheduleDB.id)
            )
            schedules = result.scalars().all()
            if schedules:
                current_time = current_time or get_current_time().strftime("%H:%M")
                await self.process_deployment(db, schedules, current_time, k8s_client)
                await db.commit()

    async def process_deployment(
        self,
        db: AsyncSession,
        schedules: list[ScheduleDB],
        current_time: str,
        k8s_client: K8sClient,
    ):
        """Process all schedules (enabled or not) of a single deployment.

        Off if ANY ENABLED schedule is in hibernation period, on otherwise.
        The on/off state and replica count are written to every row, so none is special.
        """
        namespace, deployment_name = schedules[0].namespace, schedules[0].deployment_name

        wanted_off = any(
            s.enabled and is_in_hibernation_period(s.scale_down_time, s.scale_up_time, current_time) for s in schedules
        )
        off_rows = [s for s in schedules if s.is_scaled_down]
        is_off = bool(off_rows)
        replicas = next((s.original_replicas for s in [*off_rows, *schedules] if s.original_replicas is not None), None)

        if wanted_off and not is_off:
            current = await run_in_threadpool(k8s_client.get_deployment_replicas, namespace, deployment_name)
            if current > 0 or replicas is None:
                replicas = current
            # Save the count before scaling: a failure halfway must not lose it
            for schedule in schedules:
                schedule.original_replicas = replicas
            await db.commit()
            await run_in_threadpool(k8s_client.scale_down, namespace, deployment_name)
            logger.info(f"Scaled down {namespace}/{deployment_name} from {current} to 0 replicas")
        elif not wanted_off and is_off:
            await run_in_threadpool(k8s_client.scale_up, namespace, deployment_name, replicas or 1)
            logger.info(f"Scaled up {namespace}/{deployment_name} to {replicas or 1} replicas")

        changed = wanted_off != is_off
        for schedule in schedules:
            schedule.is_scaled_down = wanted_off
            if wanted_off:
                schedule.original_replicas = replicas
            if changed:
                schedule.last_scaled_at = get_current_time()

    def is_in_hibernation_period(self, scale_down_time: str, scale_up_time: str, current_time: str) -> bool:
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
        from src.schedules.utils import is_in_hibernation_period

        return is_in_hibernation_period(scale_down_time, scale_up_time, current_time)


# Global scheduler instance
scheduler_service: SchedulerService | None = None


def get_scheduler() -> SchedulerService:
    """Get or create scheduler instance"""
    global scheduler_service
    if scheduler_service is None:
        scheduler_service = SchedulerService()
    return scheduler_service
