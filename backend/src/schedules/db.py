"""Database models for schedules module."""

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String

from src.shared.database.database import Base
from src.shared.time import get_current_time


class ScheduleDB(Base):
    """SQLAlchemy model for schedules - owned by schedules module."""

    __tablename__ = "schedules"

    id = Column(Integer, primary_key=True, index=True)
    namespace = Column(String, nullable=False, index=True)
    deployment_name = Column(String, nullable=False, index=True)
    scale_down_time = Column(String, nullable=False)  # Format: "HH:MM"
    scale_up_time = Column(String, nullable=False)  # Format: "HH:MM"
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Deployment-level state (shared across schedules for same deployment)
    # These are stored on one schedule row per deployment (first one created)
    original_replicas = Column(Integer, nullable=True)
    is_scaled_down = Column(Boolean, default=False, nullable=False)
    last_scaled_at = Column(DateTime, nullable=True)

    # Composite indexes for common query patterns
    __table_args__ = (
        # Scheduler queries: filter by enabled, group by namespace+deployment_name
        Index("ix_schedules_enabled_ns_deploy", "enabled", "namespace", "deployment_name"),
        # Lookup by namespace+deployment (for CRUD operations)
        Index("ix_schedules_ns_deploy", "namespace", "deployment_name"),
    )
