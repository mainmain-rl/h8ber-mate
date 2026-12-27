"""Audit logging utilities."""

import json
import logging
from typing import Any

from fastapi import Request

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # keep the audit trail when LOG_LEVEL is higher


async def log_action(
    user_email: str,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
):
    """
    Log an action to application logs.

    Args:
        user_email: Email of the user performing the action
        action: Action being performed (e.g., 'create_schedule', 'scale_deployment')
        resource_type: Type of resource (e.g., 'schedule', 'deployment', 'user')
        resource_id: ID or identifier of the resource
        details: Additional details about the action
        ip_address: IP address of the client
    """
    logger.info(
        "AUDIT: %s | User: %s | Resource: %s/%s | IP: %s | Details: %s",
        action,
        user_email,
        resource_type,
        resource_id,
        ip_address,
        json.dumps(details or {}),
    )


def get_client_ip(request: Request) -> str:
    """Client IP. Behind a proxy, uvicorn fills it in when FORWARDED_ALLOW_IPS trusts that proxy."""
    if request.client:
        return request.client.host

    return "unknown"
