"""Tests never use the developer's .env database or secrets."""

import os
import tempfile

os.environ.update(
    DB_TYPE="sqlite",
    SQLITE_PATH=os.path.join(tempfile.mkdtemp(), "test.db"),
    ADMIN_PASSWORD="test-password",
    JWT_SECRET_KEY="test-jwt-secret-" * 3,
    FLUXCD_OPTION="false",
    ARGOCD_OPTION="false",
)
