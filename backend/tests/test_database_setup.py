"""Tests for database session helpers, default admin creation and audit helpers."""

import json

from loguru import logger
from sqlalchemy import select
from starlette.requests import Request

from src.shared import audit
from src.shared.database import database
from src.shared.database.models import UserDB
from src.shared.settings import DatabaseType, settings


async def test_get_db_yields_a_session(monkeypatch, session_factory):
    monkeypatch.setattr(database, "AsyncSessionLocal", session_factory)

    generator = database.get_db()
    session = await anext(generator)
    assert session is not None
    await generator.aclose()


async def test_init_db_creates_schema_and_default_admin(monkeypatch, engine, session_factory):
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


def test_get_client_ip_prefers_proxy_headers():
    assert audit.get_client_ip(make_request({"X-Forwarded-For": "1.1.1.1, 2.2.2.2"})) == "1.1.1.1"
    assert audit.get_client_ip(make_request({"X-Real-IP": "3.3.3.3"})) == "3.3.3.3"
    assert audit.get_client_ip(make_request({})) == "10.0.0.9"
    assert audit.get_client_ip(make_request({}, client=None)) == "unknown"


async def test_log_action_writes_audit_line():
    messages = []
    sink = logger.add(lambda message: messages.append(message.record), level="INFO")
    try:
        await audit.log_action("a@example.com", "do_thing", "thing", "1", details={"k": "v"}, ip_address="1.2.3.4")
    finally:
        logger.remove(sink)

    [record] = messages
    assert "AUDIT: do_thing" in record["message"]
    assert json.dumps({"k": "v"}) in str(record["extra"])
