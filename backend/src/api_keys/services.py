"""API Key service functions."""

import hashlib
import secrets
from datetime import timedelta

import bcrypt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared import ApiKeyDB
from src.shared.time import get_current_time


def generate_api_key() -> str:
    """Generate a secure random API key.

    Returns:
        A secure random API key in format: hyb_<random_string>
    """
    # Generate 32 bytes = 64 hex characters
    random_part = secrets.token_hex(32)
    return f"hyb_{random_part}"


def hash_api_key(api_key: str) -> str:
    """SHA-256 is enough for a long random key, and does not block the server like bcrypt."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


async def _upgrade_bcrypt_key(db: AsyncSession, api_key: str) -> ApiKeyDB | None:
    """Keys created before SHA-256 are stored with bcrypt: verify once, then rehash."""
    result = await db.execute(
        select(ApiKeyDB).where(ApiKeyDB.prefix == api_key[:12], ApiKeyDB.key_hash.startswith("$2"), ApiKeyDB.is_active)
    )
    for db_key in result.scalars():
        if bcrypt.checkpw(api_key.encode("utf-8"), db_key.key_hash.encode("utf-8")):
            db_key.key_hash = hash_api_key(api_key)
            return db_key
    return None


async def create_api_key(
    db: AsyncSession,
    user_id: int,
    name: str,
    expires_in_days: int | None = None,
) -> tuple[ApiKeyDB, str]:
    """Create a new API key for a user.

    Args:
        db: Database session
        user_id: ID of the user creating the key
        name: User-friendly name for the key
        expires_in_days: Optional number of days until expiration

    Returns:
        Tuple of (ApiKeyDB instance, plain API key)
    """
    # Generate the API key
    api_key = generate_api_key()

    # Extract prefix (first 8 characters after 'hyb_')
    prefix = api_key[:12]  # 'hyb_' + first 8 chars

    key_hash = hash_api_key(api_key)

    # Calculate expiration date if specified
    expires_at = None
    if expires_in_days:
        expires_at = get_current_time() + timedelta(days=expires_in_days)

    # Create database record
    db_key = ApiKeyDB(
        user_id=user_id,
        key_hash=key_hash,
        name=name,
        prefix=prefix,
        expires_at=expires_at,
    )

    db.add(db_key)
    await db.commit()
    await db.refresh(db_key)

    return db_key, api_key


async def list_user_api_keys(db: AsyncSession, user_id: int) -> list[ApiKeyDB]:
    """List all API keys for a user.

    Args:
        db: Database session
        user_id: ID of the user

    Returns:
        List of ApiKeyDB instances
    """
    result = await db.execute(select(ApiKeyDB).where(ApiKeyDB.user_id == user_id).order_by(ApiKeyDB.created_at.desc()))
    return list(result.scalars().all())


async def revoke_api_key(db: AsyncSession, key_id: int, user_id: int) -> bool:
    """Revoke (delete) an API key.

    Args:
        db: Database session
        key_id: ID of the API key to revoke
        user_id: ID of the user (for authorization check)

    Returns:
        True if key was deleted, False if not found or unauthorized
    """
    result = await db.execute(select(ApiKeyDB).where(ApiKeyDB.id == key_id, ApiKeyDB.user_id == user_id))
    api_key = result.scalar_one_or_none()

    if not api_key:
        return False

    await db.delete(api_key)
    await db.commit()
    return True


async def verify_and_get_user_from_api_key(db: AsyncSession, api_key: str) -> ApiKeyDB | None:
    """Verify an API key and return the associated API key record.

    Args:
        db: Database session
        api_key: The plain API key to verify

    Returns:
        ApiKeyDB instance if valid and active, None otherwise
    """
    result = await db.execute(select(ApiKeyDB).where(ApiKeyDB.key_hash == hash_api_key(api_key), ApiKeyDB.is_active))
    db_key = result.scalar_one_or_none() or await _upgrade_bcrypt_key(db, api_key)

    if not db_key:
        return None

    # Check if key is expired
    if db_key.expires_at and get_current_time() > db_key.expires_at:
        return None

    # Update last_used_at
    db_key.last_used_at = get_current_time()
    await db.commit()

    return db_key
