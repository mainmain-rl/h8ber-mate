"""End-to-end tests: h8ber-mate running in a real Kubernetes cluster, scaling a real deployment.

Prerequisites (see e2e/deploy.sh and .github/workflows/ci.yml):
- h8ber-mate deployed with k8s/all-in-one.yaml and reachable at E2E_API_URL (kubectl port-forward);
- a deployment E2E_NAMESPACE/E2E_DEPLOYMENT with 2 replicas in a namespace labelled h8ber-mate/enabled=true;
- kubectl pointing at the same cluster.

Time windows are computed relative to "now" in the server timezone, with several minutes of margin,
so the tests do not depend on when they run.
"""

import os
import subprocess
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

API_URL = os.getenv("E2E_API_URL", "http://localhost:8000").rstrip("/")
ADMIN_EMAIL = os.getenv("E2E_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("E2E_ADMIN_PASSWORD", "ChangeThisAdminPassword123!")
NAMESPACE = os.getenv("E2E_NAMESPACE", "e2e-apps")
DEPLOYMENT = os.getenv("E2E_DEPLOYMENT", "demo")
TIMEZONE = ZoneInfo(os.getenv("E2E_TIMEZONE", "Europe/Paris"))
# The scheduler ticks every minute: allow three ticks plus slack.
SCHEDULER_TIMEOUT = int(os.getenv("E2E_SCHEDULER_TIMEOUT", "210"))
INITIAL_REPLICAS = 2
# Set by the release workflow: the version the candidate image must report on /api/health.
EXPECTED_VERSION = os.getenv("E2E_EXPECTED_VERSION")


def hhmm(offset_minutes: int = 0) -> str:
    return (datetime.now(TIMEZONE) + timedelta(minutes=offset_minutes)).strftime(
        "%H:%M"
    )


def active_window() -> tuple[str, str]:
    """A hibernation window that contains the current time."""
    return hhmm(-5), hhmm(30)


def inactive_window() -> tuple[str, str]:
    """A hibernation window that does not contain the current time."""
    return hhmm(60), hhmm(90)


def kubectl(*args: str) -> str:
    return subprocess.run(
        ["kubectl", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def replicas() -> int:
    return int(
        kubectl(
            "-n",
            NAMESPACE,
            "get",
            "deployment",
            DEPLOYMENT,
            "-o",
            "jsonpath={.spec.replicas}",
        )
        or 0
    )


def set_replicas(count: int) -> None:
    kubectl("-n", NAMESPACE, "scale", "deployment", DEPLOYMENT, f"--replicas={count}")


def wait_for_replicas(expected: int, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while True:
        current = replicas()
        if current == expected:
            return
        if time.monotonic() > deadline:
            pytest.fail(
                f"{NAMESPACE}/{DEPLOYMENT} has {current} replicas, expected {expected} after {timeout}s"
            )
        time.sleep(2)


class Api:
    def __init__(self, token: str):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"

    def request(self, method: str, path: str, expected_status: int, **kwargs):
        response = self.session.request(
            method, f"{API_URL}/api{path}", timeout=30, **kwargs
        )
        assert response.status_code == expected_status, (
            f"{method} {path}: {response.status_code} {response.text}"
        )
        return response.json() if response.content else None

    def create_schedule(self, window: tuple[str, str]) -> dict:
        body = {
            "namespace": NAMESPACE,
            "deployment_name": DEPLOYMENT,
            "scale_down_time": window[0],
            "scale_up_time": window[1],
        }
        return self.request("POST", "/schedules", 201, json=body)

    def update_schedule(self, schedule_id: int, **changes) -> dict:
        return self.request("PATCH", f"/schedules/{schedule_id}", 200, json=changes)

    def delete_schedule(self, schedule_id: int) -> None:
        self.request("DELETE", f"/schedules/{schedule_id}", 204)

    def deployment_schedules(self) -> list[dict]:
        schedules = self.request("GET", "/schedules", 200)
        return sorted(
            (
                s
                for s in schedules
                if s["namespace"] == NAMESPACE and s["deployment_name"] == DEPLOYMENT
            ),
            key=lambda s: s["id"],
        )

    def delete_all_schedules(self) -> None:
        for schedule in self.deployment_schedules():
            self.delete_schedule(schedule["id"])


@pytest.fixture(scope="session")
def api() -> Api:
    response = requests.post(
        f"{API_URL}/api/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    return Api(response.json()["access_token"])


@pytest.fixture(autouse=True)
def clean_state(api: Api):
    """Every test starts with no schedule and the demo deployment at its initial size."""
    api.delete_all_schedules()
    set_replicas(INITIAL_REPLICAS)
    yield
    api.delete_all_schedules()


def assert_shared_state(
    api: Api, *, is_scaled_down: bool, original_replicas: int
) -> None:
    schedules = api.deployment_schedules()
    assert schedules, "expected at least one schedule"
    for schedule in schedules:
        assert schedule["is_scaled_down"] is is_scaled_down, schedule
        assert schedule["original_replicas"] == original_replicas, schedule


def test_health_and_frontend_are_served():
    health = requests.get(f"{API_URL}/api/health", timeout=10)
    assert health.status_code == 200
    assert health.json()["database"] == "connected"
    if EXPECTED_VERSION:
        assert health.json()["version"] == EXPECTED_VERSION

    index = requests.get(f"{API_URL}/", timeout=10)
    assert index.status_code == 200
    assert '<div id="root">' in index.text


def test_deployment_is_listed(api: Api):
    assert NAMESPACE in api.request("GET", "/namespaces", 200)
    deployments = api.request("GET", f"/namespaces/{NAMESPACE}/deployments", 200)
    assert DEPLOYMENT in [d["name"] for d in deployments]


def test_inactive_schedule_does_not_scale(api: Api):
    schedule = api.create_schedule(inactive_window())

    assert schedule["is_scaled_down"] is False
    assert schedule["original_replicas"] == INITIAL_REPLICAS
    wait_for_replicas(INITIAL_REPLICAS)


def test_multiple_schedules_for_one_deployment(api: Api):
    """Night + lunch style: a second schedule on the same deployment is accepted and acts on its own window."""
    api.create_schedule(inactive_window())
    api.create_schedule(active_window())

    assert len(api.deployment_schedules()) == 2
    wait_for_replicas(0)
    assert_shared_state(api, is_scaled_down=True, original_replicas=INITIAL_REPLICAS)


def test_disabling_one_schedule_keeps_hibernation_while_another_is_active(api: Api):
    api.create_schedule(inactive_window())
    active_1 = api.create_schedule(active_window())
    active_2 = api.create_schedule(active_window())
    wait_for_replicas(0)

    api.update_schedule(active_1["id"], enabled=False)
    time.sleep(3)
    assert replicas() == 0, (
        "another enabled schedule is still in its hibernation window"
    )
    assert_shared_state(api, is_scaled_down=True, original_replicas=INITIAL_REPLICAS)

    api.update_schedule(active_2["id"], enabled=False)
    wait_for_replicas(INITIAL_REPLICAS)
    assert_shared_state(api, is_scaled_down=False, original_replicas=INITIAL_REPLICAS)


def test_deleting_last_active_schedule_restores_replicas(api: Api):
    inactive = api.create_schedule(inactive_window())
    active_1 = api.create_schedule(active_window())
    active_2 = api.create_schedule(active_window())
    wait_for_replicas(0)

    api.delete_schedule(active_1["id"])
    time.sleep(3)
    assert replicas() == 0, (
        "another enabled schedule is still in its hibernation window"
    )

    api.delete_schedule(active_2["id"])
    wait_for_replicas(INITIAL_REPLICAS)
    remaining = api.deployment_schedules()
    assert [s["id"] for s in remaining] == [inactive["id"]]
    assert remaining[0]["is_scaled_down"] is False


def test_scheduler_scales_down_and_restores_latest_replica_count(api: Api):
    """Drive the background scheduler (not the API shortcuts) through a full hibernation cycle.

    The deployment is resized after the schedule is created: the scheduler must restore the size it
    had when hibernation started, not the one recorded at creation time.
    """
    schedule = api.create_schedule((hhmm(2), hhmm(30)))
    assert schedule["original_replicas"] == INITIAL_REPLICAS
    set_replicas(3)

    wait_for_replicas(0, timeout=SCHEDULER_TIMEOUT)
    assert_shared_state(api, is_scaled_down=True, original_replicas=3)

    # End the window now: the next scheduler tick must scale the deployment back up.
    api.update_schedule(schedule["id"], scale_down_time=hhmm(-5), scale_up_time=hhmm(0))
    wait_for_replicas(3, timeout=SCHEDULER_TIMEOUT)
    assert_shared_state(api, is_scaled_down=False, original_replicas=3)
