"""Tests for API key services, routes, and API key authentication."""

from datetime import timedelta

from sqlalchemy import select

from src.api_keys import services
from src.shared.database.models import ApiKeyDB
from tests.conftest import auth_headers


def test_generate_api_key_format():
    key = services.generate_api_key()

    assert key.startswith("hyb_")
    assert len(key) == 4 + 64
    assert services.generate_api_key() != key


def test_hash_and_verify_api_key():
    key = services.generate_api_key()
    hashed = services.hash_api_key(key)

    assert hashed != key
    assert services.verify_api_key(key, hashed) is True
    assert services.verify_api_key(services.generate_api_key(), hashed) is False


async def test_create_api_key_without_expiry(db_session, admin_user):
    db_key, plain_key = await services.create_api_key(db_session, admin_user.id, "ci")

    assert db_key.id is not None
    assert db_key.prefix == plain_key[:12]
    assert db_key.expires_at is None
    assert services.verify_api_key(plain_key, db_key.key_hash)


async def test_create_api_key_with_expiry(db_session, admin_user):
    db_key, _ = await services.create_api_key(db_session, admin_user.id, "ci", expires_in_days=10)

    delta = db_key.expires_at - services.get_current_time()
    assert timedelta(days=9, hours=23) < delta <= timedelta(days=10)


async def test_list_and_revoke_api_keys(db_session, admin_user, regular_user):
    own_key, _ = await services.create_api_key(db_session, admin_user.id, "mine")
    await services.create_api_key(db_session, regular_user.id, "theirs")

    keys = await services.list_user_api_keys(db_session, admin_user.id)
    assert [key.name for key in keys] == ["mine"]

    # Another user cannot revoke it
    assert await services.revoke_api_key(db_session, own_key.id, regular_user.id) is False
    assert await services.revoke_api_key(db_session, own_key.id, admin_user.id) is True
    assert await services.list_user_api_keys(db_session, admin_user.id) == []


async def test_verify_api_key_updates_last_used(db_session, admin_user):
    db_key, plain_key = await services.create_api_key(db_session, admin_user.id, "ci")

    record = await services.verify_and_get_user_from_api_key(db_session, plain_key)

    assert record is not None
    assert record.id == db_key.id
    assert record.last_used_at is not None


async def test_verify_api_key_rejects_unknown_and_expired(db_session, admin_user):
    db_key, plain_key = await services.create_api_key(db_session, admin_user.id, "ci", expires_in_days=1)

    # Same prefix, different secret
    wrong_key = plain_key[:12] + "x" * (len(plain_key) - 12)
    assert await services.verify_and_get_user_from_api_key(db_session, wrong_key) is None

    db_key.expires_at = services.get_current_time() - timedelta(minutes=1)
    await db_session.commit()
    assert await services.verify_and_get_user_from_api_key(db_session, plain_key) is None


async def test_api_key_routes_lifecycle(client, regular_user, session_factory):
    headers = auth_headers(regular_user)

    created = await client.post("/api/api-keys", json={"name": "deploy", "expires_in_days": 30}, headers=headers)
    assert created.status_code == 201
    body = created.json()
    assert body["api_key"].startswith("hyb_")
    assert body["expires_at"] is not None

    listed = await client.get("/api/api-keys", headers=headers)
    assert listed.status_code == 200
    assert [key["name"] for key in listed.json()] == ["deploy"]
    assert "api_key" not in listed.json()[0]

    deleted = await client.delete(f"/api/api-keys/{body['id']}", headers=headers)
    assert deleted.status_code == 204

    async with session_factory() as session:
        assert (await session.execute(select(ApiKeyDB))).scalars().all() == []


async def test_delete_unknown_api_key(client, regular_user):
    response = await client.delete("/api/api-keys/999", headers=auth_headers(regular_user))

    assert response.status_code == 404


async def test_api_key_authenticates_requests(client, db_session, regular_user):
    _, plain_key = await services.create_api_key(db_session, regular_user.id, "ci")

    response = await client.get("/api/users/me", headers={"Authorization": f"Bearer {plain_key}"})

    assert response.status_code == 200
    assert response.json()["email"] == regular_user.email


async def test_invalid_api_key_is_rejected(client, regular_user):
    response = await client.get("/api/users/me", headers={"Authorization": "Bearer hyb_" + "0" * 64})

    assert response.status_code == 401


async def test_api_key_of_inactive_user_is_rejected(client, db_session, regular_user):
    _, plain_key = await services.create_api_key(db_session, regular_user.id, "ci")
    regular_user.is_active = False
    await db_session.commit()

    response = await client.get("/api/users/me", headers={"Authorization": f"Bearer {plain_key}"})

    assert response.status_code == 401


async def test_expiry_must_be_at_least_one_day(client, admin_user):
    for days in (0, -1, 10**12):
        body = {"name": "ci", "expires_in_days": days}
        assert (await client.post("/api/api-keys", json=body, headers=auth_headers(admin_user))).status_code == 422
