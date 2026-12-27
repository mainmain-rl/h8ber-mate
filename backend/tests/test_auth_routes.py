"""Tests for login, password change, token refresh, logout and token verification."""

from datetime import timedelta

import jwt
from sqlalchemy import select

from src.shared.auth import auth_simple
from src.shared.database.database import verify_password
from src.shared.database.models import RefreshTokenDB, UserDB, get_current_time
from src.shared.settings import settings
from tests.conftest import ADMIN_PASSWORD, USER_PASSWORD, auth_headers


async def login(client, email: str, password: str):
    return await client.post("/api/auth/login", json={"email": email, "password": password})


async def test_login_returns_tokens(client, admin_user):
    response = await login(client, admin_user.email, ADMIN_PASSWORD)

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["role"] == "admin"
    assert body["refresh_token"]
    payload = jwt.decode(body["access_token"], settings.JWT_SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert payload["user_id"] == admin_user.id


async def test_login_rejects_wrong_password(client, admin_user):
    response = await login(client, admin_user.email, "nope")

    assert response.status_code == 401


async def test_login_rejects_unknown_and_inactive_users(client, db_session, regular_user):
    assert (await login(client, "ghost@example.com", USER_PASSWORD)).status_code == 401

    regular_user.is_active = False
    await db_session.commit()
    assert (await login(client, regular_user.email, USER_PASSWORD)).status_code == 401


async def test_change_password(client, regular_user, session_factory):
    response = await client.post(
        "/api/auth/change-password",
        json={"current_password": USER_PASSWORD, "new_password": "brand-new"},
        headers=auth_headers(regular_user),
    )

    assert response.status_code == 200
    async with session_factory() as session:
        user = (await session.execute(select(UserDB).where(UserDB.id == regular_user.id))).scalar_one()
        assert verify_password("brand-new", user.hashed_password)


async def test_new_password_ends_existing_sessions(client, admin_user, regular_user):
    async def session_survives(change) -> bool:
        tokens = (await login(client, regular_user.email, USER_PASSWORD)).json()
        assert (await change()).status_code == 200
        response = await client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        return response.status_code == 200

    body = {"current_password": USER_PASSWORD, "new_password": USER_PASSWORD}
    headers = auth_headers(regular_user)
    assert not await session_survives(lambda: client.post("/api/auth/change-password", json=body, headers=headers))
    url, admin = f"/api/users/{regular_user.id}", auth_headers(admin_user)
    assert not await session_survives(lambda: client.patch(url, json={"password": USER_PASSWORD}, headers=admin))
    assert await session_survives(lambda: client.patch(url, json={"role": "user"}, headers=admin))


async def test_weak_or_too_long_passwords_are_rejected(client, admin_user):
    headers = auth_headers(admin_user)
    for password in ("", "short", "é" * 40):
        body = {"email": "new@example.com", "password": password}
        assert (await client.post("/api/users", json=body, headers=headers)).status_code == 422
        body = {"current_password": ADMIN_PASSWORD, "new_password": password}
        assert (await client.post("/api/auth/change-password", json=body, headers=headers)).status_code == 422
    assert (await login(client, admin_user.email, "a" * 80)).status_code == 401


async def test_change_password_rejects_wrong_current_password(client, regular_user):
    response = await client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong", "new_password": "brand-new"},
        headers=auth_headers(regular_user),
    )

    assert response.status_code == 400


async def test_refresh_rotates_tokens(client, admin_user):
    first = (await login(client, admin_user.email, ADMIN_PASSWORD)).json()

    refreshed = await client.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]})

    assert refreshed.status_code == 200
    second = refreshed.json()
    assert second["refresh_token"] != first["refresh_token"]

    # The old refresh token has been revoked
    reused = await client.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert reused.status_code == 401


async def test_refresh_rejects_unknown_token(client, admin_user):
    response = await client.post("/api/auth/refresh", json={"refresh_token": "not-a-token"})

    assert response.status_code == 401


async def test_logout_revokes_refresh_token(client, admin_user):
    tokens = (await login(client, admin_user.email, ADMIN_PASSWORD)).json()

    response = await client.post("/api/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 200

    refreshed = await client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 401

    # Logging out with an unknown token still succeeds
    again = await client.post("/api/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert again.status_code == 200


async def test_expired_refresh_token_is_rejected_then_removed(db_session, admin_user):
    db_token, plain = await auth_simple.create_refresh_token(db_session, admin_user.id)
    db_token.expires_at = get_current_time() - timedelta(minutes=1)
    await db_session.commit()

    assert await auth_simple.verify_and_get_user_from_refresh_token(db_session, plain) is None

    # The next login removes it
    await auth_simple.create_refresh_token(db_session, admin_user.id)
    hashes = (await db_session.execute(select(RefreshTokenDB.token_hash))).scalars().all()
    assert auth_simple.hash_refresh_token(plain) not in hashes
    assert len(hashes) == 1


async def test_refresh_token_of_inactive_user_is_rejected(db_session, admin_user):
    _, plain = await auth_simple.create_refresh_token(db_session, admin_user.id)
    admin_user.is_active = False
    await db_session.commit()

    assert await auth_simple.verify_and_get_user_from_refresh_token(db_session, plain) is None


async def test_refresh_tokens_are_hashed(db_session, admin_user):
    _, plain = await auth_simple.create_refresh_token(db_session, admin_user.id)

    stored = (await db_session.execute(select(RefreshTokenDB))).scalar_one()
    assert stored.token_hash != plain
    assert stored.token_hash == auth_simple.hash_refresh_token(plain)


async def test_invalid_jwt_is_rejected(client, admin_user):
    response = await client.get("/api/users/me", headers={"Authorization": "Bearer not.a.jwt"})

    assert response.status_code == 401


async def test_jwt_missing_claims_is_rejected(client, admin_user):
    token = auth_simple.create_access_token({"user_id": admin_user.id})

    response = await client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


async def test_jwt_for_deleted_user_is_rejected(client):
    token = auth_simple.create_access_token({"user_id": 999, "email": "gone@example.com", "role": "admin"})

    response = await client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_namespace_access_helpers():
    admin = {"role": "admin", "allowed_namespaces": []}
    user = {"role": "user", "allowed_namespaces": ["a"]}

    assert auth_simple.check_namespace_access(admin, "anything") is True
    assert auth_simple.check_namespace_access(user, "a") is True
    assert auth_simple.check_namespace_access(user, "b") is False
    assert auth_simple.filter_namespaces_by_access(admin, ["a", "b"]) == ["a", "b"]
    assert auth_simple.filter_namespaces_by_access(user, ["a", "b"]) == ["a"]
