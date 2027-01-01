"""Shared fixtures: a generic test deployment and a signed-token factory.

The token factory is a test double for the identity provider. It exists only in the
test suite; the running application has no path that accepts tokens from it.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

FIXTURE_DEPLOYMENT = Path(__file__).parent / "fixtures" / "deployment"
ISSUER = "http://localhost:8080/auth/realms/test"
AUDIENCE = "byon-api"
KID = "test-key-1"


@pytest.fixture(autouse=True)
def _test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYON_ENV", "test")
    monkeypatch.setenv("BYON_DEPLOYMENT_DIR", str(FIXTURE_DEPLOYMENT))
    monkeypatch.setenv("BYON_OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("BYON_OIDC_JWKS_URL", "http://idp.test/certs")
    monkeypatch.setenv("BYON_OIDC_ALLOWED_CLIENTS", "byon-web,byon-e2e")


class IdP:
    """Signs tokens and serves its JWKS through an httpx MockTransport."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        self.jwks: dict[str, Any] = {"keys": [{**jwk, "kid": KID, "use": "sig", "alg": "RS256"}]}
        self.jwks_requests = 0
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.jwks_requests += 1
        return httpx.Response(200, json=self.jwks)

    def claims(self, **overrides: Any) -> dict[str, Any]:
        now = int(time.time())
        base: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "user-123",
            "azp": "byon-web",
            "iat": now,
            "exp": now + 300,
            "jti": str(uuid.uuid4()),
            "preferred_username": "jdoe",
            "groups": ["/acme/branch-staff"],
            "branch_id": "B07",
        }
        base.update(overrides)
        return {k: v for k, v in base.items() if v is not None}

    def token(
        self, *, key: Any = None, kid: str = KID, alg: str = "RS256", **overrides: Any
    ) -> str:
        return jwt.encode(
            self.claims(**overrides), key or self.key, algorithm=alg, headers={"kid": kid}
        )


@pytest.fixture
def idp() -> IdP:
    return IdP()


@pytest.fixture
def bearer(idp: IdP) -> Callable[..., dict[str, str]]:
    def make(**overrides: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {idp.token(**overrides)}"}

    return make


@pytest.fixture
def make_validator(idp: IdP) -> Callable[..., Any]:
    from byon.config.deployment import load_deployment
    from byon.identity.jwks import JwksCache
    from byon.identity.tokens import TokenPolicy, TokenValidator

    def make(min_refresh_s: float = 30.0, allowed: frozenset[str] = frozenset({"byon-web"})) -> Any:
        client = httpx.AsyncClient(transport=idp.transport)
        policy = TokenPolicy(issuer=ISSUER, audience=AUDIENCE, allowed_clients=allowed)
        jwks = JwksCache("http://idp.test/certs", client, min_refresh_s=min_refresh_s)
        return TokenValidator(policy, jwks, load_deployment(FIXTURE_DEPLOYMENT).identity)

    return make


# --- in-memory platform services ------------------------------------------------------

TEST_AUDIT_KEY = b"k" * 32


class FakeUsers:
    def __init__(self) -> None:
        self.ids: dict[str, uuid.UUID] = {}

    async def ensure(self, subject: str, username: str) -> uuid.UUID:
        return self.ids.setdefault(subject, uuid.uuid4())


class FakeAudit:
    """Runs the real redaction (build_row) so tests catch content in audit details."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def record(self, *events: Any) -> None:
        from byon.audit.events import build_row

        self.rows.extend(build_row(e, TEST_AUDIT_KEY) for e in events)

    retains_payloads = False
    payloads: dict[int, str] = {}  # noqa: RUF012 - set per test

    async def read_payload(self, event_id: int) -> str | None:
        return self.payloads.get(event_id)


class FakeAdmin:
    async def documents(self) -> list[dict[str, Any]]:
        return [
            {"collection": "public", "doc_ref": "PB-01", "title": "Public doc", "chunk_count": 2}
        ]

    async def events(
        self, limit: int, event_type: str | None = None, before: int | None = None
    ) -> list[dict[str, Any]]:
        return [{"id": 2, "event_type": event_type or "tool.executed"}][:limit]

    async def chain_head(self) -> dict[str, Any] | None:
        return {"id": 2, "hash": "ab" * 32}


class FakeConversations:
    def __init__(self) -> None:
        self.items: dict[uuid.UUID, Any] = {}

    async def create(self, user_id: uuid.UUID) -> Any:
        from datetime import UTC, datetime

        from byon.storage.conversations import Conversation

        now = datetime.now(UTC)
        conv = Conversation(uuid.uuid4(), user_id, now, now, 0)
        self.items[conv.id] = conv
        return conv

    async def get_owned(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        conv = self.items.get(conversation_id)
        return conv if conv and conv.user_id == user_id else None

    async def touch(self, conversation_id: uuid.UUID) -> None:
        pass


class ScriptedLLM:
    """Test stand-in for the model: returns queued plans and answers, records prompts."""

    def __init__(self) -> None:
        self.plans: list[str] = []
        self.answers: list[str] = []
        self.calls: list[dict[str, Any]] = []
        self.fail = False

    def plan(
        self,
        outcome: str = "tools",
        steps: list[tuple[str, dict[str, Any]]] | None = None,
        **kw: Any,
    ) -> None:
        import json

        body = {"outcome": outcome, "steps": [{"tool": t, "args": a} for t, a in steps or []], **kw}
        self.plans.append(json.dumps(body))

    async def chat_json(self, messages: Any, schema: Any, options: Any) -> str:
        from byon.llm.provider import LLMUnavailableError

        self.calls.append(
            {"kind": "plan", "messages": messages, "schema": schema, "options": options}
        )
        if self.fail:
            raise LLMUnavailableError("ConnectError")
        return self.plans.pop(0) if self.plans else "not json"

    async def stream_chat(self, messages: Any, options: Any) -> Any:
        self.calls.append({"kind": "answer", "messages": messages, "options": options})
        text = self.answers.pop(0) if self.answers else "Here is what I found."
        for word in text.split(" "):
            yield word + " "


class FakeExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.knowledge_rows: list[list[Any]] = [
            [
                "c1",
                "HB-1",
                "Handbook",
                "2. Returns",
                "Returns are accepted within 7 days.",
                "public",
                0.03,
                0.8,
                True,
            ],
        ]

    async def run(self, tool: Any, values: dict[str, Any]) -> Any:
        from byon.knowledge.store import COLUMNS
        from byon.tools.sql_executor import QueryResult

        self.calls.append((tool.name, values))
        if tool.source == "knowledge":
            return QueryResult(COLUMNS, list(self.knowledge_rows), False, 2.0)
        return QueryResult(["id"], [[1], [2]], False, 1.5)


@pytest.fixture
def fake_audit() -> FakeAudit:
    return FakeAudit()


@pytest.fixture
def fake_executor() -> FakeExecutor:
    return FakeExecutor()


@pytest.fixture
def llm() -> ScriptedLLM:
    return ScriptedLLM()


@pytest.fixture
def services(idp: IdP, fake_audit: FakeAudit, fake_executor: FakeExecutor, llm: ScriptedLLM) -> Any:
    from contextlib import asynccontextmanager

    from byon.api.platform import Platform, limits_from, token_validator
    from byon.orchestrator.pipeline import Orchestrator
    from byon.tools.registry import ToolRegistry
    from byon.tools.service import ToolService

    state: dict[str, Any] = {
        "users": FakeUsers(),
        "audit": fake_audit,
        "conversations": FakeConversations(),
        "executor": fake_executor,
        "admin": FakeAdmin(),
    }

    @asynccontextmanager
    async def factory(settings: Any, deployment: Any) -> Any:
        tools = ToolService(ToolRegistry(deployment), fake_executor, fake_audit, deployment.roles)
        async with httpx.AsyncClient(transport=idp.transport) as client:
            yield Platform(
                tokens=token_validator(settings, deployment, client),
                users=state["users"],
                audit=state["audit"],
                conversations=state["conversations"],
                tools=tools,
                orchestrator=Orchestrator(
                    llm, tools, fake_audit, deployment.assistant, limits_from(settings)
                ),
                admin=state["admin"],
            )

    state["factory"] = factory
    return state


@pytest.fixture
def app_client(services: Any) -> Any:
    from fastapi.testclient import TestClient

    from byon.api.app import create_app
    from byon.config.settings import Settings

    def make(**kwargs: Any) -> TestClient:
        kwargs.setdefault("readiness_checks", [])
        return TestClient(create_app(Settings(), platform_factory=services["factory"], **kwargs))

    return make
