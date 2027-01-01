"""M0 acceptance tests for the Compose stack (architecture §9, M0 row).

Run: make up && make test-integration
"""

from __future__ import annotations

import base64
import json
import subprocess
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from autosphere.data.generate import CANARIES
from tests.integration.conftest import COMPOSE, HTTP_URL, ROOT, compose_exec

pytestmark = pytest.mark.integration


def _claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    return dict(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))))


# --- gateway and API ---------------------------------------------------------------


def test_api_liveness_through_gateway(http: httpx.Client) -> None:
    resp = http.get("/api/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert "Server" not in resp.headers


def test_api_readiness_required_dependencies_ok(http: httpx.Client) -> None:
    body = http.get("/api/readyz").json()
    assert body["checks"]["platform_db"]["status"] == "ok"
    # Also proves the public issuer matches what the API sees on the internal network.
    assert body["checks"]["identity_provider"]["status"] == "ok"
    # The LLM runtime is optional for readiness; it is absent in CI.
    assert body["status"] in {"ready", "degraded"}


# --- identity provider ---------------------------------------------------------------


EXPECTED_USERS = {
    "sales.d03": ("/autosphere/sales-consultants", "D03"),
    "sales.d01": ("/autosphere/sales-consultants", "D01"),
    "service.d03": ("/autosphere/service-advisors", "D03"),
    "service.d01": ("/autosphere/service-advisors", "D01"),
    "manager.d03": ("/autosphere/dealership-managers", "D03"),
    "analyst": ("/autosphere/regional-ops", None),
    "admin": ("/byon/platform-admins", None),
}


@pytest.mark.parametrize(("username", "expected"), EXPECTED_USERS.items())
def test_tokens_carry_issuer_audience_groups_and_scope(
    token_for: Callable[..., dict[str, Any]], username: str, expected: tuple[str, str | None]
) -> None:
    result = token_for(username)
    assert result["status"] == 200, result
    claims = _claims(result["access_token"])
    assert claims["iss"] == "https://localhost:8443/auth/realms/byon-dev"
    aud = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    assert "byon-api" in aud
    assert claims["azp"] == "byon-e2e"
    assert claims["groups"] == [expected[0]]
    assert claims.get("dealership_id") == expected[1]
    assert claims["exp"] - claims["iat"] <= 300


def test_web_client_refuses_password_grant(token_for: Callable[..., dict[str, Any]]) -> None:
    result = token_for("sales.d03", client_id="byon-web")
    assert result["status"] in (400, 401)
    assert result["error"] == "unauthorized_client"


def test_wrong_password_rejected(http: httpx.Client) -> None:
    resp = http.post(
        "/auth/realms/byon-dev/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "byon-e2e",
            "username": "analyst",
            "password": "x",
        },
    )
    assert resp.status_code == 401


# --- network isolation -----------------------------------------------------------------

EGRESS_PROBE = """
import socket, sys
results = []
for host in ("example.com", "pypi.org"):
    try:
        socket.gethostbyname(host); results.append(f"dns-ok:{host}")
    except OSError:
        results.append(f"dns-blocked:{host}")
s = socket.socket(); s.settimeout(3)
try:
    s.connect(("1.1.1.1", 443)); results.append("tcp-ok")
except OSError:
    results.append("tcp-blocked")
print(",".join(results))
"""


@pytest.mark.parametrize("service", ["api", "postgres", "keycloak", "service-api", "mcp-service"])
def test_internal_services_have_no_internet_egress(service: str) -> None:
    if service in ("api", "service-api", "mcp-service"):
        out = compose_exec(service, "python", "-c", EGRESS_PROBE)
        assert out.returncode == 0, out.stderr
        assert "tcp-blocked" in out.stdout
    else:
        # No Python in these images: use bash's /dev/tcp.
        out = compose_exec(
            service,
            "bash",
            "-c",
            "timeout 3 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443' && echo tcp-ok || echo tcp-blocked",
        )
        assert "tcp-blocked" in out.stdout, out.stdout + out.stderr


GATEWAY_PROBE = """
import urllib.request, urllib.error
for path, method in (("/api/pull", "POST"), ("/api/push", "POST"), ("/api/create", "POST"),
                     ("/api/delete", "DELETE"), ("/api/copy", "POST"), ("/api/generate", "POST")):
    req = urllib.request.Request("http://gateway:11434" + path, method=method, data=b"{}")
    try:
        code = urllib.request.urlopen(req, timeout=5).status
    except urllib.error.HTTPError as e:
        code = e.code
    print(path, code)
"""


def test_gateway_blocks_model_management_endpoints() -> None:
    out = compose_exec("api", "python", "-c", GATEWAY_PROBE)
    assert out.returncode == 0, out.stderr
    codes = dict(line.split() for line in out.stdout.strip().splitlines())
    assert codes == {
        p: "403"
        for p in (
            "/api/pull",
            "/api/push",
            "/api/create",
            "/api/delete",
            "/api/copy",
            "/api/generate",
        )
    }


def test_only_the_gateway_ingress_port_is_published() -> None:
    out = subprocess.run(  # noqa: S603
        [*COMPOSE, "ps", "--format", "json"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    rows = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    published = {
        (row["Service"], p["URL"], p["PublishedPort"])
        for row in rows
        for p in row.get("Publishers") or []
        if p.get("PublishedPort")
    }
    assert published == {("gateway", "127.0.0.1", 8443), ("gateway", "127.0.0.1", 8080)}


# --- database least privilege ------------------------------------------------------------


def test_readonly_role_reads_views(psql: Callable[..., Any]) -> None:
    out = psql(
        "byon_biz_ro",
        "byon_biz_ro_db_password",
        "autosphere_biz",
        "SELECT count(*) FROM crm.v_customer_profile",
    )
    assert out.returncode == 0, out.stderr
    manifest = json.loads((ROOT / "var/seed/manifest.json").read_text())
    assert int(out.stdout.strip()) == manifest["tables"]["crm.customer"]["rows"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM crm.customer",  # base table: not granted
        "SET transaction_read_only = off; DELETE FROM crm.v_customer_preferences",  # view write
        "SET default_transaction_read_only = off; UPDATE org.v_dealerships SET name = 'x'",
        "INSERT INTO crm.customer_preference VALUES ('C1001', 'k', 'v')",
        "CREATE TABLE crm.evil (id int)",
        "CREATE TABLE public.evil (id int)",
        "SELECT pg_read_file('/etc/passwd')",
    ],
)
def test_readonly_role_cannot_write_or_escape(psql: Callable[..., Any], sql: str) -> None:
    out = psql("byon_biz_ro", "byon_biz_ro_db_password", "autosphere_biz", sql)
    assert out.returncode != 0
    assert "permission denied" in out.stderr or "read-only transaction" in out.stderr, out.stderr


@pytest.mark.parametrize("db", ["byon_platform", "autosphere_service", "postgres"])
def test_readonly_role_confined_to_business_db(psql: Callable[..., Any], db: str) -> None:
    out = psql("byon_biz_ro", "byon_biz_ro_db_password", db, "SELECT 1")
    assert out.returncode != 0
    assert "permission denied" in out.stderr


def test_app_role_cannot_reach_business_data(psql: Callable[..., Any]) -> None:
    out = psql("byon_app", "byon_app_db_password", "autosphere_biz", "SELECT 1")
    assert out.returncode != 0


def test_service_data_loaded_and_read_only(psql: Callable[..., Any]) -> None:
    manifest = json.loads((ROOT / "var/seed/manifest.json").read_text())
    out = psql(
        "autosphere_service_app",
        "autosphere_service_db_password",
        "autosphere_service",
        "SELECT count(*) FROM service.appointment",
    )
    assert int(out.stdout.strip()) == manifest["tables"]["service.appointment"]["rows"]
    write = psql(
        "autosphere_service_app",
        "autosphere_service_db_password",
        "autosphere_service",
        "DELETE FROM service.appointment",
    )
    assert write.returncode != 0


def test_pgvector_available_in_platform_db(psql: Callable[..., Any]) -> None:
    out = psql(
        "byon_app",
        "byon_app_db_password",
        "byon_platform",
        "SELECT extname FROM pg_extension WHERE extname = 'vector'",
    )
    assert out.stdout.strip() == "vector"


# --- redaction: database logs ------------------------------------------------------------


def test_database_logs_do_not_contain_query_values(psql: Callable[..., Any]) -> None:
    """A failing query that quotes a canary value must not put it in the server log."""
    canary = CANARIES["email"]
    psql(
        "byon_biz_ro",
        "byon_biz_ro_db_password",
        "autosphere_biz",
        f"SELECT * FROM crm.customer WHERE email = '{canary}'",
    )
    psql(
        "byon_biz_ro",
        "byon_biz_ro_db_password",
        "autosphere_biz",
        f"SELECT 1/0 WHERE '{canary}' <> ''",
    )
    out = subprocess.run(  # noqa: S603
        [*COMPOSE, "logs", "--no-color", "postgres"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "permission denied" in out.stdout or "division by zero" in out.stdout
    assert canary not in out.stdout


def test_gateway_logs_redact_query_strings_and_headers() -> None:
    """Proxy error logs carry the full request; they must be redacted like access logs."""
    probe = (
        "import urllib.request\n"
        "req = urllib.request.Request('http://gateway:11434/api/version?q=GW-QS-CANARY',"
        " headers={'Authorization': 'Bearer GW-HDR-CANARY', 'X-Note': 'GW-HDR-CANARY'})\n"
        "try:\n    urllib.request.urlopen(req, timeout=5)\nexcept Exception:\n    pass\n"
    )
    compose_exec("api", "python", "-c", probe)
    out = subprocess.run(  # noqa: S603
        [*COMPOSE, "logs", "--no-color", "gateway"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "GW-QS-CANARY" not in out.stdout
    assert "GW-HDR-CANARY" not in out.stdout


def test_spa_is_served_with_strict_csp(http: httpx.Client) -> None:
    root = http.get("/")
    assert root.status_code == 200
    assert '<div id="root">' in root.text
    csp = root.headers["Content-Security-Policy"]
    for directive in (
        "default-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
    ):
        assert directive in csp
    assert root.headers["Cache-Control"] == "no-store"
    # Client-side routes such as the OIDC callback fall back to the SPA.
    assert '<div id="root">' in http.get("/callback").text


# --- HTTPS only (D16) --------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/api/healthz", "/auth/realms/byon-dev"])
def test_plain_http_only_redirects_to_https(path: str) -> None:
    resp = httpx.get(HTTP_URL + path, follow_redirects=False, timeout=10, trust_env=False)
    assert resp.status_code == 308
    assert resp.headers["location"] == f"https://localhost:8443{path}"
    assert resp.content == b""  # nothing is served over HTTP


def test_https_certificate_is_from_the_local_ca_only() -> None:
    # Without the gateway's CA the certificate is not trusted (it is a private local CA).
    with pytest.raises(httpx.ConnectError):
        httpx.get("https://localhost:8443/api/healthz", timeout=10, trust_env=False)


def test_login_metadata_is_https(http: httpx.Client) -> None:
    meta = http.get("/auth/realms/byon-dev/.well-known/openid-configuration").json()
    assert meta["issuer"] == "https://localhost:8443/auth/realms/byon-dev"
    assert meta["authorization_endpoint"].startswith("https://localhost:8443/")
    assert meta["token_endpoint"].startswith("https://localhost:8443/")
