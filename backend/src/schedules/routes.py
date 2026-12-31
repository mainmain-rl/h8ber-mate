import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.k8s.services import DeploymentNotFound, K8sClient, get_k8s_client
from src.schedules.db import ScheduleDB
from src.shared.audit import get_client_ip, log_action
from src.shared.auth.auth_simple import check_namespace_access, get_current_user
from src.shared.database import get_current_time, get_db
from src.shared.settings import settings

from .models import Schedule, ScheduleCreate, ScheduleUpdate
from .services import (
    get_deployment_schedules,
    get_deployment_state,
    has_active_schedule,
    hibernate,
    hold_scaling_lock,
    set_deployment_state,
    wake_up,
)

logger = logging.getLogger(__name__)

scheduler_router = APIRouter(prefix="/schedules", tags=["schedules"])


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


@scheduler_router.post(
    "", response_model=Schedule, status_code=status.HTTP_201_CREATED, dependencies=[Depends(hold_scaling_lock)]
)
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
    existing_schedules = await get_deployment_schedules(db, schedule_data.namespace, schedule_data.deployment_name)

    # Keep the shared deployment state consistent across schedule rows.
    original_replicas = current_replicas
    is_scaled_down = False
    last_scaled_at = None
    if existing_schedules:
        shared_replicas, is_scaled_down, last_scaled_at = get_deployment_state(existing_schedules)
        # A count saved earlier is stale once the app is running again
        if shared_replicas is not None and (is_scaled_down or current_replicas == 0):
            original_replicas = shared_replicas

    schedule = ScheduleDB(
        namespace=schedule_data.namespace,
        deployment_name=schedule_data.deployment_name,
        scale_down_time=schedule_data.scale_down_time,
        scale_up_time=schedule_data.scale_up_time,
        original_replicas=original_replicas,
        enabled=schedule_data.enabled,
        is_scaled_down=is_scaled_down,
        last_scaled_at=last_scaled_at,
    )

    deployment_schedules = existing_schedules + [schedule]
    set_deployment_state(deployment_schedules, original_replicas, is_scaled_down, last_scaled_at)
    db.add(schedule)
    await db.commit()
    await db.refresh(schedule)

    # Already in the hibernation period: scale down immediately
    if not is_scaled_down and has_active_schedule([schedule], get_current_time().strftime("%H:%M")):
        try:
            await hibernate(db, deployment_schedules, k8s)
            await db.commit()
            await db.refresh(schedule)
        except Exception as e:
            # Don't fail the creation: the scheduler tries again at the next minute
            logger.error(f"Failed to scale down deployment when creating schedule: {e}")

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


@scheduler_router.patch("/{schedule_id}", response_model=Schedule, dependencies=[Depends(hold_scaling_lock)])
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

    deployment_schedules = await get_deployment_schedules(db, schedule.namespace, schedule.deployment_name)
    state = get_deployment_state(deployment_schedules)
    set_deployment_state(deployment_schedules, *state)
    is_scaled_down = state[1]

    # Determine the new values after update
    new_scale_down_time = schedule_data.scale_down_time if schedule_data.scale_down_time is not None else schedule.scale_down_time
    new_scale_up_time = schedule_data.scale_up_time if schedule_data.scale_up_time is not None else schedule.scale_up_time

    times_changed = schedule_data.scale_down_time is not None or schedule_data.scale_up_time is not None
    if times_changed and new_scale_down_time.zfill(5) == new_scale_up_time.zfill(5):
        raise HTTPException(status_code=422, detail="scale_down_time and scale_up_time must be different")

    schedule.scale_down_time = new_scale_down_time
    schedule.scale_up_time = new_scale_up_time
    if schedule_data.enabled is not None:
        schedule.enabled = schedule_data.enabled

    current_time = get_current_time().strftime("%H:%M")
    try:
        # Keep a deployment hibernated while any other enabled schedule is active.
        if is_scaled_down and schedule_data.enabled is False and not has_active_schedule(deployment_schedules, current_time):
            await wake_up(deployment_schedules, k8s)
        elif not is_scaled_down and has_active_schedule([schedule], current_time):
            await hibernate(db, deployment_schedules, k8s)
    except Exception as e:
        # Don't fail the update: the scheduler tries again at the next minute
        logger.error(f"Failed to scale deployment when updating schedule {schedule_id}: {e}")

    await db.commit()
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


@scheduler_router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(hold_scaling_lock)])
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

    deployment_schedules = await get_deployment_schedules(db, schedule.namespace, schedule.deployment_name)
    state = get_deployment_state(deployment_schedules)
    set_deployment_state(deployment_schedules, *state)
    remaining_schedules = [existing for existing in deployment_schedules if existing.id != schedule.id]

    # Restore replicas only when no remaining schedule requires hibernation.
    if state[1] and not has_active_schedule(remaining_schedules, get_current_time().strftime("%H:%M")):
        try:
            await wake_up(deployment_schedules, k8s)
        except DeploymentNotFound:
            logger.info(f"Deleting schedule {schedule_id}: its deployment no longer exists")
        except Exception as e:
            # Without its schedule, nothing would ever retry: keep it
            logger.error(f"Schedule {schedule_id} kept: {e}")
            raise HTTPException(
                status_code=502, detail="Schedule not deleted: the deployment could not be turned back on. Try again."
            )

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
