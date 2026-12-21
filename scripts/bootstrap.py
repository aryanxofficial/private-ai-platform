"""Prepare local state for the Compose stack. Safe to re-run; it never overwrites.

Creates, under ./var (gitignored):
  var/secrets/*                    random credentials, one file per secret
  var/keycloak/users.json          generated passwords for the seeded dev users
  var/keycloak/byon-dev-realm.json realm import rendered from the committed template
  var/seed/*.csv + manifest.json   AutoSphere synthetic data

Run with: uv run python scripts/bootstrap.py   (or: make bootstrap)
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
from pathlib import Path

from autosphere.data.generate import (
    DEFAULT_SEED,
    GENERATOR_VERSION,
    TABLES,
    generate,
    write_dataset,
)

ROOT = Path(__file__).resolve().parents[1]
VAR = ROOT / "var"
SECRETS_DIR = VAR / "secrets"
KEYCLOAK_DIR = VAR / "keycloak"
SEED_DIR = VAR / "seed"
REALM_TEMPLATE = ROOT / "deployments/autosphere/keycloak/byon-dev-realm.template.json"

SECRET_NAMES = (
    "postgres_superuser_password",
    "byon_migrator_db_password",
    "byon_app_db_password",
    "byon_audit_purge_db_password",
    "byon_biz_ro_db_password",
    "autosphere_service_db_password",
    "keycloak_admin_password",
    "audit_hmac_key",
    "audit_checkpoint_key",
    # AutoSphere integration: platform -> MCP server, and MCP server -> Service API.
    "mcp_service_token",
    "service_api_token",
)
PLACEHOLDER = re.compile(r"@@PASSWORD:([a-z0-9.\-]+)@@")


def _private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)


def _write_new(path: Path, content: str) -> bool:
    """Write only if absent. Files are 0644 so container users can read their mounted
    secret. The enclosing directory is 0700, so other local users cannot."""
    if path.exists():
        return False
    path.write_text(content)
    path.chmod(0o644)
    return True


def make_secrets() -> list[str]:
    _private_dir(VAR)
    _private_dir(SECRETS_DIR)
    return [n for n in SECRET_NAMES if _write_new(SECRETS_DIR / n, secrets.token_urlsafe(32))]


def render_realm() -> tuple[dict[str, str], bool]:
    _private_dir(KEYCLOAK_DIR)
    template = REALM_TEMPLATE.read_text()
    users_file = KEYCLOAK_DIR / "users.json"
    created = not users_file.exists()
    users: dict[str, str] = {} if created else json.loads(users_file.read_text())
    for username in sorted(set(PLACEHOLDER.findall(template))):
        users.setdefault(username, secrets.token_urlsafe(18))
    users_file.write_text(json.dumps(users, indent=2) + "\n")
    users_file.chmod(0o600)
    rendered = PLACEHOLDER.sub(lambda m: users[m.group(1)], template)
    realm_file = KEYCLOAK_DIR / "byon-dev-realm.json"
    realm_file.write_text(rendered)
    realm_file.chmod(0o644)
    return users, created


def _seed_is_current() -> bool:
    """The kept seed must cover every table the generator now writes (e.g. a table added
    in a later milestone); otherwise regenerate rather than fail inside initdb."""
    path = SEED_DIR / "manifest.json"
    if not path.exists():
        return False
    try:
        manifest = json.loads(path.read_text())
    except ValueError:
        return False
    if manifest.get("generator_version") != GENERATOR_VERSION:
        return False
    tables = manifest.get("tables", {})
    return set(TABLES) <= set(tables) and all(
        (SEED_DIR / (t.replace(".", "_") + ".csv")).exists() for t in TABLES
    )


def make_seed(force: bool) -> dict[str, object] | None:
    manifest = None
    if force or not _seed_is_current():
        manifest = write_dataset(generate(DEFAULT_SEED), SEED_DIR, DEFAULT_SEED)
    # Synthetic data, read by the postgres user inside the container.
    SEED_DIR.chmod(0o755)
    for f in SEED_DIR.iterdir():
        f.chmod(0o644)
    return manifest


def main() -> int:
    force_seed = "--reseed" in sys.argv
    os.umask(0o077)
    created_secrets = make_secrets()
    users, users_created = render_realm()
    manifest = make_seed(force_seed)

    print(
        f"secrets:  {len(created_secrets)} created, {len(SECRET_NAMES) - len(created_secrets)} kept"
    )
    print(f"realm:    {KEYCLOAK_DIR.relative_to(ROOT)}/byon-dev-realm.json")
    print(f"seed:     {'generated' if manifest else 'kept'} ({SEED_DIR.relative_to(ROOT)})")
    if users_created and sys.stdout.isatty() and not os.environ.get("CI"):
        print("\nDev users (shown once; also stored in var/keycloak/users.json):")
        for name, password in users.items():
            print(f"  {name:12s} {password}")
    elif users_created:
        # Never print credentials into non-interactive logs (e.g. public CI runs).
        print(f"dev users: {len(users)} created; passwords in var/keycloak/users.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
