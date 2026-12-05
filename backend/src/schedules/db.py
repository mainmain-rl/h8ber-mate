"""Database models for schedules module."""

from datetime import UTC, datetime

import pytz
from sqlalchemy import Boolean, Column, DateTime, Integer, String, inspect
from sqlalchemy.engine import Connection

from src.shared.database.database import Base
from src.shared.settings import settings

# Get configured timezone
tz = pytz.timezone(settings.TIMEZONE)


def get_current_time():
    """Get current time in configured timezone as naive datetime for PostgreSQL."""
    utc_now = datetime.now(UTC)
    local_time = utc_now.astimezone(tz)
    return local_time.replace(tzinfo=None)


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

    # Mirrored across schedules so deleting or disabling any row preserves deployment state.
    original_replicas = Column(Integer, nullable=True)
    is_scaled_down = Column(Boolean, default=False, nullable=False)
    last_scaled_at = Column(DateTime, nullable=True)


def migrate_schedule_unique_constraint(connection: Connection) -> None:
    """Remove the legacy one-schedule-per-deployment constraint without losing data."""
    constraints = inspect(connection).get_unique_constraints("schedules")
    deployment_constraint = [
        constraint for constraint in constraints if set(constraint["column_names"] or []) == {"namespace", "deployment_name"}
    ]
    if not deployment_constraint:
        return

    if connection.dialect.name == "sqlite":
        if inspect(connection).has_table("schedules_legacy_backup"):
            raise RuntimeError("Cannot migrate schedules: schedules_legacy_backup already exists")

        connection.exec_driver_sql("CREATE TABLE schedules_legacy_backup AS SELECT * FROM schedules")
        connection.exec_driver_sql("DROP TABLE schedules")
        ScheduleDB.__table__.create(connection)

        columns = [column.name for column in ScheduleDB.__table__.columns]
        quoted_columns = ", ".join(connection.dialect.identifier_preparer.quote(column) for column in columns)
        connection.exec_driver_sql(
            f"INSERT INTO schedules ({quoted_columns}) SELECT {quoted_columns} FROM schedules_legacy_backup"
        )
        connection.exec_driver_sql("DROP TABLE schedules_legacy_backup")
        return

    if connection.dialect.name == "postgresql":
        for constraint in deployment_constraint:
            if constraint["name"] is None:
                raise RuntimeError("Cannot migrate schedules: deployment unique constraint has no name")
            quoted_name = connection.dialect.identifier_preparer.quote(constraint["name"])
            connection.exec_driver_sql(f"ALTER TABLE schedules DROP CONSTRAINT {quoted_name}")
        return

    raise RuntimeError(f"Cannot migrate schedules on unsupported database: {connection.dialect.name}")
