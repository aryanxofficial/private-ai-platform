"""Typed platform settings.

Values come from defaults, then ``BYON_*`` environment variables. Secrets are never
read from YAML: each secret has a ``*_file`` setting pointing at a mounted secret
file (e.g. ``/run/secrets/byon_app_db_password``), resolved once at startup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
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
    secrets_dir: Path = Path("/run/secrets")
    # Direct tool invocation for development and tests; same policy gate as the orchestrator.
    enable_tool_api: bool = False
    # How often MCP schema pins are re-checked in the background (they are also checked
    # on every call; this only hides tools that would fail).
    mcp_verify_interval_s: float = Field(default=300.0, ge=5, le=3600)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    # Platform metadata database (role: byon_app).
    platform_db_host: str = "postgres"
    platform_db_port: int = 5432
    platform_db_name: str = "byon_platform"
    platform_db_user: str = "byon_app"
    platform_db_password: SecretStr | None = None
    platform_db_password_file: Path | None = None
    # Schema migrations run as a separate, more privileged role (one-shot container).
    migrator_db_user: str = "byon_migrator"
    migrator_db_password: SecretStr | None = None
    migrator_db_password_file: Path | None = None
    # Purges expired audit payloads; may only DELETE from audit_payload (§6.10).
    purge_db_user: str = "byon_audit_purge"
    purge_db_password: SecretStr | None = None
    purge_db_password_file: Path | None = None
    purge_interval_s: float = Field(default=86400.0, ge=60, le=7 * 86400)

    # Key for keyed hashes of prompt/response content in the audit log (§6.10).
    audit_hmac_key: SecretStr | None = None
    audit_hmac_key_file: Path | None = None
    # Signs chain-head checkpoints, written outside the database (§6.10). A separate key
    # from the content HMAC key; without a path no checkpoints are written (tests only).
    audit_checkpoint_key: SecretStr | None = None
    audit_checkpoint_key_file: Path | None = None
    audit_checkpoint_path: Path | None = None
    audit_checkpoint_interval_s: float = Field(default=60.0, ge=1, le=3600)

    # Identity provider. The issuer is the *public* URL that appears in tokens; the
    # API reaches the IdP on the internal network, so key and discovery URLs are
    # configured separately instead of trusting discovery (architecture §6.2).
    oidc_issuer: str = "https://localhost:8443/auth/realms/byon-dev"
    oidc_internal_base_url: str = "http://keycloak:8080/auth/realms/byon-dev"
    oidc_jwks_url: str = "http://keycloak:8080/auth/realms/byon-dev/protocol/openid-connect/certs"
    oidc_audience: str = "byon-api"
    # Comma-separated client IDs (token `azp`) the API accepts. Dev compose adds the
    # test-only client; any other deployment should list only its web client.
    oidc_allowed_clients: str = "byon-web"

    # LLM runtime, reached only through the gateway's allowlisted route.
    ollama_base_url: str = "http://gateway:11434"
    # Proposed D17 (docs/benchmarks/m0-analysis.md): qwen3:4b, thinking off, 4K context.
    llm_chat_model: str = "qwen3:4b"
    llm_allowed_models: str = "qwen3:4b,qwen3:8b"  # comma-separated
    llm_think: bool | None = False
    llm_num_ctx: int = 4096
    llm_plan_max_tokens: int = 256
    llm_answer_max_tokens: int = 300
    llm_timeout_s: float = 120.0
    # Embeddings (D17): nomic-embed-text expects task prefixes on inputs.
    llm_embed_model: str = "nomic-embed-text"
    embed_doc_prefix: str = "search_document: "
    embed_query_prefix: str = "search_query: "
    # Below this cosine similarity a chunk only counts if it also matches keywords.
    knowledge_min_similarity: float = 0.5

    readiness_timeout_s: float = 2.0

    @model_validator(mode="after")
    def _resolve_secret_files(self) -> Settings:
        for field in (
            "platform_db_password",
            "migrator_db_password",
            "audit_hmac_key",
            "audit_checkpoint_key",
            "purge_db_password",
        ):
            path = getattr(self, f"{field}_file")
            if getattr(self, field) is None and path is not None:
                setattr(self, field, read_secret_file(f"BYON_{field.upper()}_FILE", path))
        return self
