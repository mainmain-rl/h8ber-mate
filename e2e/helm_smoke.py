"""Smoke test of a Helm release of h8ber-mate: its data must survive a pod restart.

Usage: python e2e/helm_smoke.py <namespace> <release>

Signs in as the admin, creates a user, restarts the h8ber-mate pod (and the chart's PostgreSQL
pod when there is one), then checks that the user is still there. Needs kubectl and requests.
"""

import os
import socket
import subprocess
import sys
import time
import uuid
from contextlib import closing, contextmanager

import requests

ADMIN_EMAIL = os.getenv("E2E_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("E2E_ADMIN_PASSWORD", "ChangeThisAdminPassword123!")


def kubectl(*args: str) -> str:
    return subprocess.run(["kubectl", *args], check=True, capture_output=True, text=True).stdout.strip()


def free_port() -> int:
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def port_forward(namespace: str, service: str):
    port = free_port()
    proc = subprocess.Popen(
        ["kubectl", "-n", namespace, "port-forward", f"svc/{service}", f"{port}:80"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                if requests.get(f"{url}/api/health", timeout=5).status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(2)
        else:
            raise RuntimeError(f"{url}/api/health never answered 200")
        yield url
    finally:
        proc.terminate()
        proc.wait()


def login(url: str) -> requests.Session:
    response = requests.post(
        f"{url}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=30
    )
    assert response.status_code == 200, response.text
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    return session


def user_emails(session: requests.Session, url: str) -> list[str]:
    response = session.get(f"{url}/api/users", timeout=30)
    assert response.status_code == 200, response.text
    return [user["email"] for user in response.json()["users"]]


def restart(namespace: str, kind: str, name: str) -> None:
    kubectl("-n", namespace, "rollout", "restart", f"{kind}/{name}")
    kubectl("-n", namespace, "rollout", "status", f"{kind}/{name}", "--timeout=240s")


def main(namespace: str, release: str) -> None:
    service = release if "h8ber-mate" in release else f"{release}-h8ber-mate"
    email = f"helm-smoke-{uuid.uuid4().hex[:8]}@example.com"

    with port_forward(namespace, service) as url:
        health = requests.get(f"{url}/api/health", timeout=10).json()
        print(f"health before restart: {health}")
        session = login(url)
        response = session.post(
            f"{url}/api/users", json={"email": email, "password": "SmokeTest123!", "role": "user"}, timeout=30
        )
        assert response.status_code == 201, response.text
        assert email in user_emails(session, url)

    postgresql = f"{service}-postgresql"
    if kubectl("-n", namespace, "get", "statefulset", "-o", "name", "--ignore-not-found", postgresql):
        restart(namespace, "statefulset", postgresql)
    restart(namespace, "deployment", service)

    with port_forward(namespace, service) as url:
        session = login(url)
        emails = user_emails(session, url)
        assert email in emails, f"{email} lost after the restart: {emails}"
    print(f"OK: {email} survived the restart")


if __name__ == "__main__":
    main(*sys.argv[1:3])
