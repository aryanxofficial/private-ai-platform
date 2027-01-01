from __future__ import annotations

from pathlib import Path

import pytest

from byon.config.settings import SecretFileError, Settings


def test_secret_is_read_from_file(tmp_path: Path) -> None:
    secret = tmp_path / "db_password"
    secret.write_text("s3cret-value\n")
    settings = Settings(platform_db_password_file=secret)
    assert settings.platform_db_password is not None
    assert settings.platform_db_password.get_secret_value() == "s3cret-value"


def test_secret_value_not_in_repr(tmp_path: Path) -> None:
    secret = tmp_path / "db_password"
    secret.write_text("s3cret-value")
    assert "s3cret-value" not in repr(Settings(platform_db_password_file=secret))


def test_missing_secret_file_fails_fast_without_leaking(tmp_path: Path) -> None:
    with pytest.raises(SecretFileError, match="cannot read secret file"):
        Settings(platform_db_password_file=tmp_path / "missing")


def test_empty_secret_file_rejected(tmp_path: Path) -> None:
    secret = tmp_path / "empty"
    secret.write_text("  \n")
    with pytest.raises(SecretFileError, match="empty"):
        Settings(platform_db_password_file=secret)


def test_env_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYON_OIDC_AUDIENCE", "custom-api")
    assert Settings().oidc_audience == "custom-api"
