from __future__ import annotations

from pathlib import Path

import pytest

from byon.config.deployment import DeploymentConfigError, load_deployment
from byon.domain.principal import Principal
from byon.policy.permissions import effective_permissions, grants

FIXTURE = Path(__file__).parent / "fixtures" / "deployment"


def principal(*roles: str) -> Principal:
    return Principal(subject="s", username="u", client_id="c", roles=frozenset(roles))


def test_effective_permissions_union_and_unknown_roles() -> None:
    roles = load_deployment(FIXTURE).roles
    assert effective_permissions(principal("analyst", "ghost"), roles) == {
        "reports:read",
        "knowledge:read:public",
    }
    assert effective_permissions(principal(), roles) == frozenset()


@pytest.mark.parametrize(
    ("held", "required", "ok"),
    [
        (["knowledge:read:*"], "knowledge:read:policies", True),
        (["knowledge:read:*"], "knowledge:manage", False),
        (["knowledge:read:*"], "knowledge:read", False),
        (["orders:read"], "orders:read", True),
        (["orders:read"], "orders:write", False),
        ([], "orders:read", False),
    ],
)
def test_grants(held: list[str], required: str, ok: bool) -> None:
    assert grants(held, required) is ok


def test_invalid_deployment_fails_fast(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "deployment.yaml").write_text("name: x\n")
    (tmp_path / "config" / "roles.yaml").write_text(
        "identity:\n  group_roles: {/g: [missing]}\nroles:\n  r: {permissions: [a:b]}\n"
    )
    with pytest.raises(DeploymentConfigError, match="undefined roles"):
        load_deployment(tmp_path)


def test_malformed_permission_rejected(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "deployment.yaml").write_text("name: x\n")
    (tmp_path / "config" / "roles.yaml").write_text(
        "identity: {}\nroles:\n  r: {permissions: ['DROP TABLE']}\n"
    )
    with pytest.raises(DeploymentConfigError, match="malformed"):
        load_deployment(tmp_path)
