"""Shared time utilities."""

from datetime import UTC, datetime

import pytz

from src.shared.settings import settings


def get_current_time() -> datetime:
    """Get current time in configured timezone as naive datetime."""
    utc_now = datetime.now(UTC)
    local_time = utc_now.astimezone(pytz.timezone(settings.TIMEZONE))
    return local_time.replace(tzinfo=None)
