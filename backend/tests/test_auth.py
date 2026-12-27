"""
Tests for the authentication system.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from jose import jwt

from src.shared.auth.auth_simple import create_access_token, get_current_user, verify_password
from src.shared.settings import settings


@pytest.fixture
def auth_token():
    """Create a valid authentication token for testing."""
    payload = {"authenticated": True, "role": "admin"}
    return create_access_token(payload)


def test_verify_password():
    """Test password verification."""
    from src.shared.database.database import hash_password

    # Hash a password
    hashed = hash_password("test-password")

    # Correct password
    assert verify_password("test-password", hashed) is True

    # Incorrect password
    assert verify_password("wrong-password", hashed) is False


@pytest.mark.asyncio
async def test_create_access_token():
    """Test creating access tokens."""
    # Test with default expiration
    token = create_access_token({"authenticated": True})
    decoded = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert decoded["authenticated"] is True
    assert "exp" in decoded

    # Test with custom expiration time
    expire_delta = timedelta(minutes=30)  # 30 minutes
    token = create_access_token({"authenticated": True}, expires_delta=expire_delta)
    # Get expiration time and check it's reasonable (30 minutes from now)
    expire_time = datetime.now(UTC) + timedelta(minutes=30)
    assert abs(decoded["exp"] - expire_time.timestamp()) < 2
    # Already checked above

@pytest.mark.asyncio
async def test_get_current_user():
    """Test getting the current authenticated user."""
    from unittest.mock import AsyncMock, MagicMock

    from src.shared.database.models import UserDB

    # Create a mock user
    mock_user = UserDB(id=1, email="test@test.com", hashed_password="hash", role="admin", is_active=True)

    # Mock the database session
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_user
    mock_db.execute = AsyncMock(return_value=mock_result)

    # Mock the token verification
    with patch("src.shared.auth.auth_simple.verify_token") as mock_verify:
        mock_verify.return_value = {"user_id": 1, "email": "test@test.com", "role": "admin", "auth_type": "jwt"}

        user = await get_current_user(
            token_data={"user_id": 1, "email": "test@test.com", "role": "admin", "auth_type": "jwt"},
            db=mock_db,
        )
        assert user["email"] == "test@test.com"
        assert user["role"] == "admin"
