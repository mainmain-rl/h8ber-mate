"""Tests for the user management API."""

from sqlalchemy import select

from src.shared.database.database import verify_password
from src.shared.database.models import UserDB, UserNamespaceDB
from tests.conftest import auth_headers


async def test_me_returns_current_user_with_namespaces(client, regular_user):
    response = await client.get("/api/users/me", headers=auth_headers(regular_user))

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "user@example.com"
    assert body["role"] == "user"
    assert body["allowed_namespaces"] == ["team-a"]


async def test_me_requires_authentication(client):
    response = await client.get("/api/users/me")

    assert response.status_code in (401, 403)


async def test_list_users_requires_admin(client, regular_user):
    response = await client.get("/api/users", headers=auth_headers(regular_user))

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin privileges required"


async def test_list_users_paginates_and_counts_all(client, admin_user, regular_user):
    response = await client.get("/api/users", params={"skip": 1, "limit": 1}, headers=auth_headers(admin_user))

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert len(body["users"]) == 1
    assert body["users"][0]["email"] == "user@example.com"
    assert body["users"][0]["allowed_namespaces"] == ["team-a"]


async def test_get_user(client, admin_user, regular_user):
    response = await client.get(f"/api/users/{regular_user.id}", headers=auth_headers(admin_user))

    assert response.status_code == 200
    assert response.json()["allowed_namespaces"] == ["team-a"]


async def test_get_user_not_found(client, admin_user):
    response = await client.get("/api/users/999", headers=auth_headers(admin_user))

    assert response.status_code == 404


async def test_create_user_with_namespaces(client, admin_user, session_factory):
    response = await client.post(
        "/api/users",
        json={"email": "new@example.com", "password": "secret-password", "role": "user", "allowed_namespaces": ["ns1", "ns2"]},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new@example.com"
    assert sorted(body["allowed_namespaces"]) == ["ns1", "ns2"]

    async with session_factory() as session:
        user = (await session.execute(select(UserDB).where(UserDB.email == "new@example.com"))).scalar_one()
        assert verify_password("secret-password", user.hashed_password)


async def test_create_admin_ignores_namespaces(client, admin_user, session_factory):
    response = await client.post(
        "/api/users",
        json={"email": "boss@example.com", "password": "secret-password", "role": "admin", "allowed_namespaces": ["ns1"]},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 201
    assert response.json()["allowed_namespaces"] == []
    async with session_factory() as session:
        rows = (await session.execute(select(UserNamespaceDB))).scalars().all()
        assert rows == []


async def test_create_user_rejects_duplicate_email(client, admin_user, regular_user):
    response = await client.post(
        "/api/users",
        json={"email": regular_user.email, "password": "secret-password"},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


async def test_create_user_rejects_unknown_role(client, admin_user):
    response = await client.post(
        "/api/users",
        json={"email": "x@example.com", "password": "secret-password", "role": "root"},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 422


async def test_update_user_fields_and_namespaces(client, admin_user, regular_user, session_factory):
    response = await client.patch(
        f"/api/users/{regular_user.id}",
        json={
            "email": "renamed@example.com",
            "password": "new-secret",
            "is_active": False,
            "allowed_namespaces": ["team-b"],
        },
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "renamed@example.com"
    assert body["is_active"] is False
    assert body["allowed_namespaces"] == ["team-b"]

    async with session_factory() as session:
        user = (await session.execute(select(UserDB).where(UserDB.id == regular_user.id))).scalar_one()
        assert verify_password("new-secret", user.hashed_password)


async def test_update_user_to_admin_drops_namespaces(client, admin_user, regular_user):
    response = await client.patch(
        f"/api/users/{regular_user.id}",
        json={"role": "admin", "allowed_namespaces": ["team-b"]},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 200
    assert response.json()["role"] == "admin"
    assert response.json()["allowed_namespaces"] == []


async def test_update_user_rejects_email_in_use(client, admin_user, regular_user):
    response = await client.patch(
        f"/api/users/{regular_user.id}",
        json={"email": admin_user.email},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Email already in use"


async def test_update_user_rejects_unknown_role(client, admin_user, regular_user):
    response = await client.patch(
        f"/api/users/{regular_user.id}",
        json={"role": "root"},
        headers=auth_headers(admin_user),
    )

    assert response.status_code == 400


async def test_update_user_not_found(client, admin_user):
    response = await client.patch("/api/users/999", json={"is_active": True}, headers=auth_headers(admin_user))

    assert response.status_code == 404


async def test_delete_user(client, admin_user, regular_user, session_factory):
    response = await client.delete(f"/api/users/{regular_user.id}", headers=auth_headers(admin_user))

    assert response.status_code == 204
    async with session_factory() as session:
        assert (await session.execute(select(UserDB).where(UserDB.id == regular_user.id))).scalar_one_or_none() is None


async def test_delete_user_cannot_delete_self(client, admin_user):
    response = await client.delete(f"/api/users/{admin_user.id}", headers=auth_headers(admin_user))

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot delete yourself"


async def test_delete_user_not_found(client, admin_user):
    response = await client.delete("/api/users/999", headers=auth_headers(admin_user))

    assert response.status_code == 404


async def test_admin_cannot_demote_or_deactivate_themselves(client, admin_user):
    url, headers = f"/api/users/{admin_user.id}", auth_headers(admin_user)
    for change in ({"role": "user"}, {"is_active": False}):
        assert (await client.patch(url, json=change, headers=headers)).status_code == 400
    assert (await client.patch(url, json={"role": "admin", "is_active": True}, headers=headers)).status_code == 200
