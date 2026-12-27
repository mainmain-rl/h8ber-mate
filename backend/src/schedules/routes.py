import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.k8s.services import DeploymentNotFoundError, K8sClient, get_k8s_client
from src.schedules.db import ScheduleDB
from src.schedules.services import get_scheduler
from src.shared.audit import get_client_ip, log_action
from src.shared.auth.auth_simple import check_namespace_access, get_current_user
from src.shared.database import get_db
from src.shared.settings import settings

from .models import Schedule, ScheduleCreate, ScheduleUpdate

scheduler_router = APIRouter(prefix="/schedules", tags=["schedules"])
logger = logging.getLogger(__name__)


async def _apply_now(namespace: str, deployment_name: str, k8s: K8sClient) -> None:
    """Scale right away. A failure is only logged: the scheduler retries every minute."""
    try:
        await get_scheduler().reconcile(namespace, deployment_name, k8s)
    except Exception as e:
        logger.error(f"Failed to scale {namespace}/{deployment_name}: {e}")


@scheduler_router.get("", response_model=list[Schedule])
async def get_schedules(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> ScheduleDB:
    """Get all schedules (filtered by user's allowed namespaces for non-admin users)"""
    result = await db.execute(
        select(ScheduleDB).order_by(ScheduleDB.created_at.desc()),
    )
    all_schedules = result.scalars().all()

    # Filter schedules by user's allowed namespaces
    if current_user["role"] == "admin":
        return all_schedules
    else:
        # Non-admin users only see schedules for their allowed namespaces
        return [s for s in all_schedules if s.namespace in current_user["allowed_namespaces"]]


@scheduler_router.get("/{schedule_id}", response_model=Schedule)
async def get_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
) -> ScheduleDB:
    """Get a specific schedule"""
    result = await db.execute(
        select(ScheduleDB).where(ScheduleDB.id == schedule_id),
    )
    schedule = result.scalar_one_or_none()

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    # Check if user has access to this schedule's namespace
    if not check_namespace_access(current_user, schedule.namespace):
        raise HTTPException(status_code=403, detail="You do not have access to this schedule")

    return schedule


@scheduler_router.post("", response_model=Schedule, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    schedule_data: ScheduleCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    k8s: K8sClient = Depends(get_k8s_client),
) -> ScheduleDB:
    """Create a new schedule"""
    # Check if user has access to this namespace
    if not check_namespace_access(current_user, schedule_data.namespace):
        raise HTTPException(
            status_code=403,
            detail=f"You do not have access to namespace '{schedule_data.namespace}'",
        )

    # Check if namespace is allowed (has required label)
    is_allowed = await run_in_threadpool(
        k8s.is_namespace_allowed,
        schedule_data.namespace,
        settings.labels.NAMESPACE_LABEL_KEY,
        settings.labels.NAMESPACE_LABEL_VALUE,
    )

    if not is_allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Namespace '{schedule_data.namespace}' is not allowed. "
            f"Add label {settings.labels.NAMESPACE_LABEL_KEY}={settings.labels.NAMESPACE_LABEL_VALUE} to enable scheduling.",
        )

    # Verify deployment exists and get current replicas
    try:
        current_replicas = await run_in_threadpool(
            k8s.get_deployment_replicas,
            schedule_data.namespace,
            schedule_data.deployment_name,
        )
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Deployment not found: {str(e)}")

    # Create schedule (multiple schedules per deployment are now allowed)
    # Check if any existing schedule for this deployment has deployment state
    result = await db.execute(
        select(ScheduleDB).where(
            ScheduleDB.namespace == schedule_data.namespace,
            ScheduleDB.deployment_name == schedule_data.deployment_name,
        )
    )
    existing_schedules = result.scalars().all()

    # A new schedule inherits the state of a deployment that is already off
    off = next((s for s in existing_schedules if s.is_scaled_down), None)

    schedule = ScheduleDB(
        namespace=schedule_data.namespace,
        deployment_name=schedule_data.deployment_name,
        scale_down_time=schedule_data.scale_down_time,
        scale_up_time=schedule_data.scale_up_time,
        original_replicas=off.original_replicas if off else current_replicas,
        enabled=schedule_data.enabled,
        is_scaled_down=off is not None,
        last_scaled_at=off.last_scaled_at if off else None,
    )

    db.add(schedule)
    await db.commit()

    await _apply_now(schedule.namespace, schedule.deployment_name, k8s)
    await db.refresh(schedule)

    # Log the action
    await log_action(
        user_email=current_user["email"],
        action="create_schedule",
        resource_type="schedule",
        resource_id=str(schedule.id),
        details={
            "namespace": schedule.namespace,
            "deployment_name": schedule.deployment_name,
            "scale_down_time": schedule.scale_down_time,
            "scale_up_time": schedule.scale_up_time,
        },
        ip_address=get_client_ip(request),
    )

    return schedule


@scheduler_router.patch("/{schedule_id}", response_model=Schedule)
async def update_schedule(
    schedule_id: int,
    schedule_data: ScheduleUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    k8s: K8sClient = Depends(get_k8s_client),
) -> ScheduleDB:
    """Update a schedule"""
    result = await db.execute(select(ScheduleDB).where(ScheduleDB.id == schedule_id))
    schedule = result.scalar_one_or_none()

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    # Check if user has access to this schedule's namespace
    if not check_namespace_access(current_user, schedule.namespace):
        raise HTTPException(status_code=403, detail="You do not have access to this schedule")

    changes = schedule_data.model_dump(exclude_none=True)
    times_changed = "scale_down_time" in changes or "scale_up_time" in changes
    new_down = changes.get("scale_down_time", schedule.scale_down_time)
    if times_changed and new_down == changes.get("scale_up_time", schedule.scale_up_time):
        raise HTTPException(status_code=422, detail="scale_down_time and scale_up_time must be different")

    for field, value in changes.items():
        setattr(schedule, field, value)
    await db.commit()

    await _apply_now(schedule.namespace, schedule.deployment_name, k8s)
    await db.refresh(schedule)

    # Log the action
    await log_action(
        user_email=current_user["email"],
        action="update_schedule",
        resource_type="schedule",
        resource_id=str(schedule.id),
        details={
            "namespace": schedule.namespace,
            "deployment_name": schedule.deployment_name,
            "scale_down_time": schedule.scale_down_time,
            "scale_up_time": schedule.scale_up_time,
            "enabled": schedule.enabled,
        },
        ip_address=get_client_ip(request),
    )

    return schedule


@scheduler_router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    schedule_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    k8s: K8sClient = Depends(get_k8s_client),
) -> None:
    """Delete a schedule"""
    result = await db.execute(select(ScheduleDB).where(ScheduleDB.id == schedule_id))
    schedule = result.scalar_one_or_none()

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    # Check if user has access to this schedule's namespace
    if not check_namespace_access(current_user, schedule.namespace):
        raise HTTPException(status_code=403, detail="You do not have access to this schedule")

    # Disable first and apply: the row is only removed once the deployment is in the right state
    schedule.enabled = False
    await db.commit()
    try:
        await get_scheduler().reconcile(schedule.namespace, schedule.deployment_name, k8s)
    except DeploymentNotFoundError:
        pass  # nothing left to restore
    except Exception as e:
        logger.error(f"Failed to restore {schedule.namespace}/{schedule.deployment_name} before delete: {e}")
        raise HTTPException(
            status_code=502,
            detail="Could not restore the deployment. The schedule is disabled and will be retried; delete it again later.",
        )
    await db.refresh(schedule)

    # Save details for audit log before deleting
    schedule_details = {
        "namespace": schedule.namespace,
        "deployment_name": schedule.deployment_name,
        "scale_down_time": schedule.scale_down_time,
        "scale_up_time": schedule.scale_up_time,
    }

    await db.delete(schedule)
    await db.commit()

    # Log the action
    await log_action(
        user_email=current_user["email"],
        action="delete_schedule",
        resource_type="schedule",
        resource_id=str(schedule_id),
        details=schedule_details,
        ip_address=get_client_ip(request),
    )

    return None
