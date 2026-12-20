"""Typed platform settings.

Values come from defaults, then ``BYON_*`` environment variables. Secrets are never
read from YAML: each secret has a ``*_file`` setting pointing at a mounted secret
file (e.g. ``/run/secrets/byon_app_db_password``), resolved once at startup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SecretFileError(RuntimeError):
    """A configured secret file is missing, unreadable or empty.

    Not a ValueError on purpose: pydantic would wrap it in a ValidationError that echoes
    the input. Startup must fail with only the setting name and path.
    """


def read_secret_file(setting_name: str, path: Path) -> SecretStr:
    """Read a secret file; the error never contains the secret value."""
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise SecretFileError(f"{setting_name}: cannot read secret file {path}") from exc
    if not value:
        raise SecretFileError(f"{setting_name}: secret file {path} is empty")
    return SecretStr(value)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BYON_", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    deployment_dir: Path = Path("/app/deployment")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    # Platform metadata database (role: byon_app).
    platform_db_host: str = "postgres"
    platform_db_port: int = 5432
    platform_db_name: str = "byon_platform"
    platform_db_user: str = "byon_app"
    platform_db_password: SecretStr | None = None
    platform_db_password_file: Path | None = None

    # Identity provider. The issuer is the *public* URL that appears in tokens; the
    # API reaches the IdP on the internal network, so key and discovery URLs are
    # configured separately instead of trusting discovery (architecture §6.2).
    oidc_issuer: str = "http://localhost:8080/auth/realms/byon-dev"
    oidc_internal_base_url: str = "http://keycloak:8080/auth/realms/byon-dev"
    oidc_jwks_url: str = "http://keycloak:8080/auth/realms/byon-dev/protocol/openid-connect/certs"
    oidc_audience: str = "byon-api"
    # Comma-separated client IDs (token `azp`) the API accepts. Dev compose adds the
    # test-only client; any other deployment should list only its web client.
    oidc_allowed_clients: str = "byon-web"

    # LLM runtime, reached only through the gateway's allowlisted route.
    ollama_base_url: str = "http://gateway:11434"

    readiness_timeout_s: float = 2.0

    @model_validator(mode="after")
    def _resolve_secret_files(self) -> Settings:
        if self.platform_db_password is None and self.platform_db_password_file is not None:
            self.platform_db_password = read_secret_file(
                "BYON_PLATFORM_DB_PASSWORD_FILE", self.platform_db_password_file
            )
        return self
