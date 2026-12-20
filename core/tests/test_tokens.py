"""Token validation fails closed on every check (architecture §6.2, M1 acceptance)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from typing import Any

import jwt
import pytest

from byon.identity.tokens import InvalidTokenError


def run(validator: Any, token: str) -> Any:
    return asyncio.run(validator.validate(token))


def reason(validator: Any, token: str) -> str:
    with pytest.raises(InvalidTokenError) as exc:
        run(validator, token)
    return exc.value.reason


def test_valid_token_maps_groups_and_attributes(idp: Any, make_validator: Any) -> None:
    p = run(make_validator(), idp.token(groups=["/acme/branch-staff", "/acme/unknown"]))
    assert p.subject == "user-123"
    assert p.username == "jdoe"
    assert p.roles == frozenset({"branch_staff"})
    assert dict(p.attributes) == {"branch_id": "B07"}


def test_unknown_groups_grant_nothing(idp: Any, make_validator: Any) -> None:
    p = run(make_validator(), idp.token(groups=["/other/admins"]))
    assert p.roles == frozenset()


def test_malformed_groups_claim_grants_nothing(idp: Any, make_validator: Any) -> None:
    assert run(make_validator(), idp.token(groups="/acme/admins")).roles == frozenset()


def test_attribute_failing_pattern_is_dropped(idp: Any, make_validator: Any) -> None:
    p = run(make_validator(), idp.token(branch_id="B07' OR 1=1"))
    assert "branch_id" not in p.attributes


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"exp": int(time.time()) - 120}, "expired"),
        ({"nbf": int(time.time()) + 600}, "not_yet_valid"),
        ({"iss": "http://evil.test/realms/test"}, "wrong_issuer"),
        ({"aud": "account"}, "wrong_audience"),
        ({"azp": "byon-e2e"}, "client_not_allowed"),
        ({"sub": None}, "missing_claim"),
        ({"azp": None}, "missing_claim"),
        ({"exp": None}, "missing_claim"),
    ],
)
def test_claim_checks(
    idp: Any, make_validator: Any, overrides: dict[str, Any], expected: str
) -> None:
    assert reason(make_validator(), idp.token(**overrides)) == expected


def test_signature_from_another_key_rejected(idp: Any, make_validator: Any) -> None:
    assert reason(make_validator(), idp.token(key=idp.other_key)) == "bad_signature"


def test_tampered_payload_rejected(idp: Any, make_validator: Any) -> None:
    header, payload, sig = idp.token().split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["groups"] = ["/acme/admins"]
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    assert reason(make_validator(), f"{header}.{forged}.{sig}") == "bad_signature"


def test_alg_none_rejected(idp: Any, make_validator: Any) -> None:
    unsigned = jwt.encode(idp.claims(), key=None, algorithm="none", headers={"kid": "test-key-1"})
    assert reason(make_validator(), unsigned) == "algorithm_not_allowed"


def test_hmac_with_public_key_rejected(idp: Any, make_validator: Any) -> None:
    """Algorithm confusion: an attacker signs HS256 using the public key as the secret."""
    from cryptography.hazmat.primitives import serialization

    pem = idp.key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    signing_input = (
        b64(json.dumps({"alg": "HS256", "kid": "test-key-1"}).encode())
        + "."
        + b64(json.dumps(idp.claims()).encode())
    )
    sig = hmac.new(pem, signing_input.encode(), hashlib.sha256).digest()
    assert reason(make_validator(), f"{signing_input}.{b64(sig)}") == "algorithm_not_allowed"


def test_unknown_kid_rejected(idp: Any, make_validator: Any) -> None:
    assert reason(make_validator(), idp.token(kid="rotated-away")) == "unknown_kid"


def test_garbage_rejected(make_validator: Any) -> None:
    assert reason(make_validator(), "not-a-jwt") == "malformed"


def test_jwks_refresh_is_rate_limited(idp: Any, make_validator: Any) -> None:
    validator = make_validator(min_refresh_s=3600)

    async def burst() -> None:
        for i in range(20):
            with pytest.raises(InvalidTokenError):
                await validator.validate(idp.token(kid=f"random-{i}"))

    asyncio.run(burst())
    assert idp.jwks_requests == 1


def test_key_rotation_picks_up_new_kid(idp: Any, make_validator: Any) -> None:
    validator = make_validator(min_refresh_s=0)

    async def flow() -> None:
        await validator.validate(idp.token())
        new_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(idp.other_key.public_key(), as_dict=True)
        idp.jwks["keys"].append({**new_jwk, "kid": "test-key-2", "use": "sig", "alg": "RS256"})
        p = await validator.validate(idp.token(key=idp.other_key, kid="test-key-2"))
        assert p.subject == "user-123"

    asyncio.run(flow())


def test_symmetric_keys_in_jwks_are_ignored(idp: Any, make_validator: Any) -> None:
    idp.jwks["keys"] = [{"kty": "oct", "kid": "test-key-1", "k": "c2VjcmV0", "alg": "HS256"}]
    assert reason(make_validator(), idp.token()) == "unknown_kid"
