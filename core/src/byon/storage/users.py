"""Just-in-time user records and role sync. Only the subject and username are kept."""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

UPSERT_USER = text(
    """
    INSERT INTO app_user (idp_subject, username) VALUES (:subject, :username)
    ON CONFLICT (idp_subject)
    DO UPDATE SET last_seen_at = now(), username = EXCLUDED.username
    RETURNING id
    """
)


class UserDirectory:
    """Maps IdP subjects to platform user IDs, writing at most once per ``ttl_s`` per user."""

    def __init__(self, engine: AsyncEngine, ttl_s: float = 300.0) -> None:
        self._engine = engine
        self._ttl_s = ttl_s
        self._cache: dict[str, tuple[uuid.UUID, float]] = {}

    async def ensure(self, subject: str, username: str) -> uuid.UUID:
        hit = self._cache.get(subject)
        if hit and time.monotonic() - hit[1] < self._ttl_s:
            return hit[0]
        async with self._engine.begin() as conn:
            user_id = (
                await conn.execute(UPSERT_USER, {"subject": subject, "username": username})
            ).scalar_one()
        self._cache[subject] = (user_id, time.monotonic())
        return uuid.UUID(str(user_id))


async def sync_roles(engine: AsyncEngine, roles: Mapping[str, str]) -> None:
    """Make the ``role`` table match the deployment package (name -> description)."""
    async with engine.begin() as conn:
        for name, description in roles.items():
            await conn.execute(
                text(
                    "INSERT INTO role (name, description) VALUES (:n, :d) "
                    "ON CONFLICT (name) DO UPDATE SET description = EXCLUDED.description"
                ),
                {"n": name, "d": description},
            )
        await conn.execute(
            text("DELETE FROM role WHERE NOT (name = ANY(:names))"), {"names": list(roles)}
        )
