"""Fixtures for integration tests against the running Compose stack (`make up`)."""

from __future__ import annotations

import json
import os
import shlex
import ssl
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE_URL = os.environ.get("BYON_BASE_URL", "https://localhost:8443")
HTTP_URL = "http://localhost:8080"  # redirects only
CA_FILE = ROOT / "var" / "caddy-root.crt"
REALM = f"{BASE_URL}/auth/realms/byon-dev"
COMPOSE = shlex.split(
    os.environ.get("BYON_COMPOSE", "docker compose -f infra/compose/compose.yaml")
)


@pytest.fixture(scope="session", autouse=True)
def _normal_stack_only() -> None:
    """The bench overlay deliberately publishes Postgres and gives it a routable network,
    which these tests correctly flag as violations. Refuse to run against it."""
    out = subprocess.run(
        [  # noqa: S607 - docker from PATH, like the COMPOSE command
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.project=byon",
            "--filter",
            "label=com.docker.compose.service=ballast",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.stdout.strip():
        pytest.exit(
            "The benchmark stack is running. Integration tests need the normal stack: "
            "run `make bench-down && make up`, then `make test-integration`.",
            returncode=2,
        )


def gateway_ca() -> ssl.SSLContext:
    """Trust only the gateway's local CA (D16), exported the same way as `make trust-ca`."""
    subprocess.run(  # noqa: S603 - fixed argv
        [*COMPOSE, "cp", "gateway:/data/caddy/pki/authorities/local/root.crt", str(CA_FILE)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return ssl.create_default_context(cafile=str(CA_FILE))


@pytest.fixture(scope="session")
def http() -> httpx.Client:
    client = httpx.Client(base_url=BASE_URL, timeout=15, trust_env=False, verify=gateway_ca())
    # `compose up --wait` returns when containers are healthy; give the gateway's
    # routes and Keycloak's realm a moment to answer before the first test.
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if (
                client.get("/api/healthz").status_code == 200
                and client.get("/auth/realms/byon-dev/.well-known/openid-configuration").status_code
                == 200
            ):
                break
        except httpx.TransportError:
            pass
        time.sleep(1)
    return client


@pytest.fixture(scope="session")
def ollama() -> Any:
    """Real Ollama if one is listening on :11434 (the Mac); otherwise a fake one that the
    gateway reaches through the same route. Yields the fake's request log, or None."""
    from tests.integration.fake_ollama import FakeOllama, port_in_use

    if port_in_use():
        yield None
    else:
        with FakeOllama() as fake:
            yield fake


@pytest.fixture(scope="session")
def ingested(ollama: Any) -> subprocess.CompletedProcess[str]:
    """Ingest the deployment's documents once, as the API's own role, through the gateway."""
    out = subprocess.run(  # noqa: S603 - fixed argv
        [*COMPOSE, "run", "--rm", "-T", "api", "python", "-m", "byon.knowledge.ingest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    return out


@pytest.fixture(scope="session")
def dev_users() -> dict[str, str]:
    return dict(json.loads((ROOT / "var/keycloak/users.json").read_text()))


def secret(name: str) -> str:
    return (ROOT / "var/secrets" / name).read_text().strip()


def compose_exec(
    service: str, *cmd: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env_args = [arg for k, v in (env or {}).items() for arg in ("-e", f"{k}={v}")]
    return subprocess.run(  # noqa: S603 - fixed argv, test-only
        [*COMPOSE, "exec", "-T", *env_args, service, *cmd],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture(scope="session")
def psql() -> Callable[..., subprocess.CompletedProcess[str]]:
    """Run SQL inside the postgres container as a given role, over TCP with its password."""

    def run(role: str, password_secret: str, db: str, sql: str) -> subprocess.CompletedProcess[str]:
        return compose_exec(
            "postgres",
            "psql",
            "-h",
            "127.0.0.1",
            "-U",
            role,
            "-d",
            db,
            "-v",
            "ON_ERROR_STOP=1",
            "-tA",
            "-c",
            sql,
            env={"PGPASSWORD": secret(password_secret)},
        )

    return run


@pytest.fixture(scope="session")
def token_for(http: httpx.Client, dev_users: dict[str, str]) -> Callable[[str], dict[str, object]]:
    def get(username: str, client_id: str = "byon-e2e") -> dict[str, object]:
        resp = http.post(
            f"{REALM}/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "scope": "openid",
                "client_id": client_id,
                "username": username,
                "password": dev_users[username],
            },
        )
        return {"status": resp.status_code, **resp.json()}

    return get
