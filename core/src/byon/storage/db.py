"""Database engines, one per role. The runtime never holds the migrator's credentials."""

from __future__ import annotations

from pydantic import SecretStr
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from byon.config.settings import Settings


def url(settings: Settings, user: str, password: SecretStr | None, *, driver: str) -> URL:
    return URL.create(
        drivername=driver,
        username=user,
        password=password.get_secret_value() if password else None,
        host=settings.platform_db_host,
        port=settings.platform_db_port,
        database=settings.platform_db_name,
    )


def platform_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        url(
            settings,
            settings.platform_db_user,
            settings.platform_db_password,
            driver="postgresql+psycopg",
        ),
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
