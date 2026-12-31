"""Tests for database session helpers, default admin creation and audit helpers."""

import logging

import pytest
from sqlalchemy import select
from starlette.requests import Request

from src.shared import audit
from src.shared.database import database
from src.shared.database.models import UserDB
from src.shared.settings import DatabaseType, Environment, settings


async def test_get_db_yields_a_session(monkeypatch, session_factory):
    monkeypatch.setattr(database, "AsyncSessionLocal", session_factory)

    generator = database.get_db()
    session = await anext(generator)
    assert session is not None
    await generator.aclose()


async def test_public_admin_password_is_refused_outside_development(monkeypatch, engine, session_factory):
    monkeypatch.setattr(database, "AsyncSessionLocal", session_factory)
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "admin")
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        await database.create_default_admin()

    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.DEVELOPMENT)
    await database.create_default_admin()


async def test_init_db_creates_schema_and_default_admin(monkeypatch, engine, session_factory):
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "not-the-default")
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "AsyncSessionLocal", session_factory)

    await database.init_db()
    # Running it again must not create a second admin
    await database.init_db()

    async with session_factory() as session:
        admins = (await session.execute(select(UserDB).where(UserDB.role == "admin"))).scalars().all()
    assert [admin.email for admin in admins] == [settings.ADMIN_EMAIL]
    assert database.verify_password(settings.ADMIN_PASSWORD, admins[0].hashed_password)


def test_database_description_never_includes_credentials(monkeypatch):
    monkeypatch.setattr(settings, "DB_TYPE", DatabaseType.SQLITE)
    assert database.database_description() == f"SQLite database at: {settings.SQLITE_PATH}"

    monkeypatch.setattr(settings, "DB_TYPE", DatabaseType.POSTGRESQL)
    description = database.database_description()
    assert description.startswith("PostgreSQL database at: ")
    assert settings.DB_PASSWORD not in description


def make_request(headers: dict[str, str], client=("10.0.0.9", 1234)) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
        "query_string": b"",
        "client": client,
    }
    return Request(scope)


def test_get_client_ip_ignores_headers_anyone_can_send():
    assert audit.get_client_ip(make_request({"X-Forwarded-For": "1.1.1.1", "X-Real-IP": "3.3.3.3"})) == "10.0.0.9"
    assert audit.get_client_ip(make_request({}, client=None)) == "unknown"


async def test_log_action_writes_audit_line_with_details(caplog):
    caplog.set_level(logging.WARNING)  # LOG_LEVEL=WARNING must not hide the audit trail
    logging.getLogger("src.shared.audit").setLevel(logging.INFO)
    caplog.handler.setLevel(logging.NOTSET)

    await audit.log_action("{a}@example.com", "do_thing", "thing", "1", details={"k": "v"}, ip_address="1.2.3.4")

    [record] = caplog.records
    assert "AUDIT: do_thing | User: {a}@example.com" in record.getMessage()
    assert '{"k": "v"}' in record.getMessage()
