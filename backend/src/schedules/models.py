"""Models for scheduling scaling operations on Kubernetes deployments."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

TimeOfDay = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class ScheduleBase(BaseModel):
    """Base schedule model"""

    namespace: str = Field(..., description="Kubernetes namespace")
    deployment_name: str = Field(..., description="Deployment name")
    scale_down_time: TimeOfDay = Field(..., description="Scale down time (HH:MM format)")
    scale_up_time: TimeOfDay = Field(..., description="Scale up time (HH:MM format)")

    @model_validator(mode="after")
    def check_times_not_equal(self) -> "ScheduleBase":
        """Ensure scale_down_time and scale_up_time are not equal."""
        if self.scale_down_time == self.scale_up_time:
            raise ValueError("scale_down_time and scale_up_time must be different")
        return self


class ScheduleCreate(ScheduleBase):
    """Model for creating a new schedule"""

    enabled: bool = True


class ScheduleUpdate(BaseModel):
    """Model for updating a schedule"""

    scale_down_time: TimeOfDay | None = None
    scale_up_time: TimeOfDay | None = None
    enabled: bool | None = None


class Schedule(BaseModel):
    """Complete schedule model. No validation: one bad stored row must not break the list."""

    id: int
    namespace: str
    deployment_name: str
    scale_down_time: str
    scale_up_time: str
    enabled: bool = Field(
        default=True,
        description="Whether the schedule is enabled",
    )
    original_replicas: int | None = Field(
        None,
        description="Original number of replicas to restore",
    )
    is_scaled_down: bool = Field(default=False, description="Whether the deployment is currently scaled down")
    last_scaled_at: datetime | None = Field(None, description="Last time the deployment was scaled")
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class DeploymentInfo(BaseModel):
    """Kubernetes deployment information"""

    name: str
    namespace: str
    replicas: int
    available_replicas: int
