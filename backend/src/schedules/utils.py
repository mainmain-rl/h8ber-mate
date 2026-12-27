"""Shared utilities for schedules module."""


def is_in_hibernation_period(scale_down_time: str, scale_up_time: str, current_time: str) -> bool:
    """
    Check if current time is within the hibernation period (between scale_down and scale_up).
    Handles both same-day and overnight periods.

    Examples:
    - scale_down=22:00, scale_up=08:00, current=23:00 → True (overnight period)
    - scale_down=22:00, scale_up=08:00, current=07:00 → True (overnight period)
    - scale_down=22:00, scale_up=08:00, current=10:00 → False
    - scale_down=13:00, scale_up=14:00, current=13:30 → True (same-day period)
    """
    # Rows saved before times were strict can hold "9:00", or two equal times.
    scale_down_time, scale_up_time = scale_down_time.zfill(5), scale_up_time.zfill(5)
    if scale_down_time == scale_up_time:
        return False

    if scale_down_time < scale_up_time:
        # Same-day period (e.g., 13:00 to 14:00)
        return scale_down_time <= current_time < scale_up_time
    else:
        # Overnight period (e.g., 22:00 to 08:00)
        return current_time >= scale_down_time or current_time < scale_up_time
