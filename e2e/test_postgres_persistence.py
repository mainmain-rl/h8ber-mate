"""End-to-end tests: k8s/all-in-one.yaml stores h8ber-mate's data in its PostgreSQL StatefulSet.

The app must use PostgreSQL (DB_TYPE=postgresql), not its SQLite default inside the container, so a
schedule survives both an app pod restart and a PostgreSQL pod restart.

This module restarts the h8ber-mate pod, which ends any `kubectl port-forward` opened before (such
as the one at E2E_API_URL in CI). It opens its own port-forward afterwards and must stay the last
module collected: pytest collects e2e/test_*.py in alphabetical order.
"""

import os
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

API_URL = os.getenv("E2E_API_URL", "http://localhost:8000").rstrip("/")
ADMIN_EMAIL = os.getenv("E2E_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("E2E_ADMIN_PASSWORD", "ChangeThisAdminPassword123!")
NAMESPACE = os.getenv("E2E_NAMESPACE", "e2e-apps")
DEPLOYMENT = os.getenv("E2E_DEPLOYMENT", "demo")
TIMEZONE = ZoneInfo(os.getenv("E2E_TIMEZONE", "Europe/Paris"))
APP_NAMESPACE = "h8ber-mate"


def kubectl(*args: str) -> str:
    return subprocess.run(["kubectl", *args], check=True, capture_output=True, text=True).stdout.strip()


def app_logs() -> str:
    return kubectl("-n", APP_NAMESPACE, "logs", "deployment/h8ber-mate", "-c", "h8ber-mate", "--tail=-1")


def login(api_url: str) -> requests.Session:
    response = requests.post(
        f"{api_url}/api/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    return session


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def port_forward() -> Iterator[str]:
    """A fresh port-forward to the h8ber-mate Service, yielding its base URL once /api/health answers."""
    port = free_port()
    process = subprocess.Popen(
        ["kubectl", "-n", APP_NAMESPACE, "port-forward", "svc/h8ber-mate", f"{port}:80"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                if requests.get(f"{url}/api/health", timeout=5).status_code == 200:
                    break
            except requests.ConnectionError:
                pass
            if process.poll() is not None or time.monotonic() > deadline:
                process.kill()
                raise AssertionError(f"port-forward to svc/h8ber-mate failed: {process.communicate()[1]}")
            time.sleep(1)
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


def restart_app_and_database() -> None:
    old_uid = kubectl("-n", APP_NAMESPACE, "get", "pod", "postgres-0", "-o", "jsonpath={.metadata.uid}")
    kubectl("-n", APP_NAMESPACE, "delete", "pod", "postgres-0", "--wait=true")
    deadline = time.monotonic() + 60
    while True:  # wait for the StatefulSet to recreate the pod before waiting for it to be ready
        uid = subprocess.run(
            ["kubectl", "-n", APP_NAMESPACE, "get", "pod", "postgres-0", "-o", "jsonpath={.metadata.uid}"],
            capture_output=True,
            text=True,
        ).stdout.strip()
        if uid and uid != old_uid:
            break
        assert time.monotonic() < deadline, "postgres-0 was not recreated"
        time.sleep(1)
    kubectl("-n", APP_NAMESPACE, "wait", "--for=condition=Ready", "pod/postgres-0", "--timeout=180s")
    kubectl("-n", APP_NAMESPACE, "rollout", "restart", "deployment/h8ber-mate")
    kubectl("-n", APP_NAMESPACE, "rollout", "status", "deployment/h8ber-mate", "--timeout=240s")


def test_app_uses_postgresql():
    logs = app_logs()
    assert "Using PostgreSQL database at: postgres:5432/" in logs, logs
    assert "Using SQLite" not in logs, logs


def test_schedule_survives_app_and_database_restarts():
    # A window an hour away: the schedule is stored but does not scale the demo deployment.
    now = datetime.now(TIMEZONE)
    body = {
        "namespace": NAMESPACE,
        "deployment_name": DEPLOYMENT,
        "scale_down_time": (now + timedelta(minutes=60)).strftime("%H:%M"),
        "scale_up_time": (now + timedelta(minutes=90)).strftime("%H:%M"),
    }
    response = login(API_URL).post(f"{API_URL}/api/schedules", json=body, timeout=30)
    assert response.status_code == 201, response.text
    created = response.json()

    restart_app_and_database()

    assert "Using PostgreSQL database at: postgres:5432/" in app_logs()
    with port_forward() as url:
        api = login(url)  # the admin user survived too
        schedules = api.get(f"{url}/api/schedules", timeout=30).json()
        assert created["id"] in [s["id"] for s in schedules], schedules
        assert api.delete(f"{url}/api/schedules/{created['id']}", timeout=30).status_code == 204
