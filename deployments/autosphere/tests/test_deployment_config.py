"""The AutoSphere package must load with the core's validator, and keep its
security-relevant properties."""

from __future__ import annotations

from pathlib import Path

from byon.config.deployment import load_deployment

PACKAGE = Path(__file__).resolve().parents[1]


def test_package_loads() -> None:
    cfg = load_deployment(PACKAGE)
    assert cfg.name == "autosphere"
    assert set(cfg.roles) == {
        "sales_consultant",
        "service_advisor",
        "dealership_manager",
        "regional_ops_analyst",
        "platform_admin",
    }


def test_platform_admin_has_no_business_data_access() -> None:
    perms = load_deployment(PACKAGE).roles["platform_admin"].permissions
    assert not [p for p in perms if p.split(":")[0] in {"inventory", "crm", "service"}]


def test_dealership_roles_are_scoped() -> None:
    roles = load_deployment(PACKAGE).roles
    for name in ("sales_consultant", "service_advisor", "dealership_manager"):
        assert roles[name].scope_attribute == "dealership_id"


def test_every_realm_group_is_mapped() -> None:
    import json

    realm = json.loads((PACKAGE / "keycloak/byon-dev-realm.template.json").read_text())
    groups = {f"/{g['name']}/{s['name']}" for g in realm["groups"] for s in g["subGroups"]}
    assert groups == set(load_deployment(PACKAGE).identity.group_roles)


def test_tools_pass_the_sql_guard_and_match_permissions() -> None:
    from byon.tools.registry import ToolRegistry

    cfg = load_deployment(PACKAGE)
    registry = ToolRegistry(cfg)  # raises if any tool's SQL is unsafe
    perms = {p for r in cfg.roles.values() for p in r.permissions}
    for tool in registry:
        if tool.source == "knowledge":
            for collection in tool.collections:
                assert f"knowledge:read:{collection}" in perms, collection
        else:
            assert tool.required_permission in perms, tool.name
