"""Integration tests for the schedules table migration on real database engines.

SQLite always runs. PostgreSQL runs when TEST_POSTGRES_URL is set, e.g.
postgresql+asyncpg://user:password@localhost:5432/h8ber-mate (the CI provides one).
"""

import os

import pytest
from sqlalchemy import Boolean, Column, DateTime, Integer, MetaData, String, Table, UniqueConstraint, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.schedules.db import ScheduleDB, get_current_time, migrate_schedule_unique_constraint

POSTGRES_URL = os.getenv("TEST_POSTGRES_URL")

BACKENDS = [pytest.param("sqlite", id="sqlite")]
if POSTGRES_URL:
    BACKENDS.append(pytest.param("postgresql", id="postgresql"))


def legacy_schedules_table() -> Table:
    """The schedules table as created by v0.1.0, with one schedule per deployment."""
    metadata = MetaData()
    return Table(
        "schedules",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("namespace", String, nullable=False),
        Column("deployment_name", String, nullable=False),
        Column("scale_down_time", String, nullable=False),
        Column("scale_up_time", String, nullable=False),
        Column("original_replicas", Integer, nullable=True),
        Column("enabled", Boolean, nullable=False),
        Column("is_scaled_down", Boolean, nullable=False),
        Column("last_scaled_at", DateTime, nullable=True),
        Column("created_at", DateTime, nullable=False),
        Column("updated_at", DateTime, nullable=False),
        UniqueConstraint("namespace", "deployment_name", name="uix_namespace_deployment"),
    )


@pytest.fixture(params=BACKENDS)
async def engine(request, tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path / 'migration.db'}" if request.param == "sqlite" else POSTGRES_URL
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.exec_driver_sql("DROP TABLE IF EXISTS schedules")
        await connection.exec_driver_sql("DROP TABLE IF EXISTS schedules_legacy_backup")
    yield engine
    async with engine.begin() as connection:
        await connection.exec_driver_sql("DROP TABLE IF EXISTS schedules")
    await engine.dispose()


def make_schedule(scale_down_time: str, scale_up_time: str, **state) -> ScheduleDB:
    return ScheduleDB(
        namespace="test-ns",
        deployment_name="test-deployment",
        scale_down_time=scale_down_time,
        scale_up_time=scale_up_time,
        enabled=True,
        **state,
    )


async def deployment_unique_constraints(engine) -> list[dict]:
    async with engine.connect() as connection:
        constraints = await connection.run_sync(lambda conn: inspect(conn).get_unique_constraints("schedules"))
    return [c for c in constraints if set(c["column_names"] or []) == {"namespace", "deployment_name"}]


async def test_fresh_database_accepts_multiple_schedules_per_deployment(engine):
    async with engine.begin() as connection:
        await connection.run_sync(ScheduleDB.metadata.create_all, tables=[ScheduleDB.__table__])
        await connection.run_sync(migrate_schedule_unique_constraint)

    async with AsyncSession(engine) as session:
        session.add_all([make_schedule("22:00", "08:00"), make_schedule("13:00", "14:00")])
        await session.commit()
        rows = (await session.execute(select(ScheduleDB))).scalars().all()

    assert len(rows) == 2
    assert await deployment_unique_constraints(engine) == []


async def test_legacy_table_is_migrated_without_data_loss(engine):
    legacy = legacy_schedules_table()
    now = get_current_time()
    async with engine.begin() as connection:
        await connection.run_sync(legacy.metadata.create_all)
        await connection.execute(
            legacy.insert().values(
                namespace="test-ns",
                deployment_name="test-deployment",
                scale_down_time="22:00",
                scale_up_time="08:00",
                original_replicas=3,
                enabled=True,
                is_scaled_down=True,
                last_scaled_at=now,
                created_at=now,
                updated_at=now,
            )
        )

    # Sanity check: the legacy schema really rejects a second schedule.
    async with engine.begin() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                legacy.insert().values(
                    namespace="test-ns",
                    deployment_name="test-deployment",
                    scale_down_time="13:00",
                    scale_up_time="14:00",
                    enabled=True,
                    is_scaled_down=False,
                    created_at=now,
                    updated_at=now,
                )
            )

    assert len(await deployment_unique_constraints(engine)) == 1

    # Run the migration twice: it must be idempotent.
    for _ in range(2):
        async with engine.begin() as connection:
            await connection.run_sync(ScheduleDB.metadata.create_all, tables=[ScheduleDB.__table__])
            await connection.run_sync(migrate_schedule_unique_constraint)

    assert await deployment_unique_constraints(engine) == []

    async with AsyncSession(engine) as session:
        existing = (await session.execute(select(ScheduleDB))).scalars().one()
        assert (existing.scale_down_time, existing.scale_up_time) == ("22:00", "08:00")
        assert existing.original_replicas == 3
        assert existing.is_scaled_down is True
        assert existing.last_scaled_at is not None

        session.add(make_schedule("13:00", "14:00", original_replicas=3, is_scaled_down=True))
        await session.commit()

        rows = (await session.execute(select(ScheduleDB).order_by(ScheduleDB.id))).scalars().all()

    assert [(r.scale_down_time, r.scale_up_time) for r in rows] == [("22:00", "08:00"), ("13:00", "14:00")]
    # New rows must get fresh ids after the migration (sequence / autoincrement preserved).
    assert rows[1].id > rows[0].id
