"""Shared fixtures: an in-memory database and an HTTP client for the API router."""

from unittest.mock import MagicMock

import bcrypt
import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.k8s.services import get_k8s_client
from src.router import router
from src.schedules.db import ScheduleDB  # noqa: F401  (registers the schedules table on Base.metadata)
from src.shared.auth.auth_simple import create_access_token
from src.shared.auth.routes import limiter
from src.shared.database.database import Base, get_db, hash_password
from src.shared.database.models import UserDB, UserNamespaceDB

ADMIN_PASSWORD = "admin-password"
USER_PASSWORD = "user-password"


@pytest.fixture(autouse=True)
def cheap_bcrypt(monkeypatch):
    """Hash with the lowest cost: the default one takes most of the test time."""
    gensalt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: gensalt(rounds=4))


@pytest.fixture
async def engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
def session_factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)


@pytest.fixture
async def db_session(session_factory):
    async with session_factory() as session:
        yield session


@pytest.fixture
async def admin_user(db_session) -> UserDB:
    user = UserDB(email="admin@example.com", hashed_password=hash_password(ADMIN_PASSWORD), role="admin", is_active=True)
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.fixture
async def regular_user(db_session) -> UserDB:
    user = UserDB(email="user@example.com", hashed_password=hash_password(USER_PASSWORD), role="user", is_active=True)
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserNamespaceDB(user_id=user.id, namespace="team-a"))
    await db_session.commit()
    await db_session.refresh(user)
    return user


def auth_headers(user: UserDB) -> dict[str, str]:
    token = create_access_token({"user_id": user.id, "email": user.email, "role": user.role})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def k8s_mock() -> MagicMock:
    return MagicMock()


@pytest.fixture
def app(session_factory, k8s_mock) -> FastAPI:
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(router, prefix="/api")

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_k8s_client] = lambda: k8s_mock
    return app


@pytest.fixture
async def client(app):
    limiter.enabled = False
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    limiter.enabled = True
