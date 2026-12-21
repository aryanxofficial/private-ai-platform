"""Conversation metadata (D12): owner, timestamps and turn count. No content."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True, slots=True)
class Conversation:
    id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    last_activity_at: datetime
    turn_count: int


class ConversationStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(self, user_id: uuid.UUID) -> Conversation:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "INSERT INTO conversation (user_id) VALUES (:u) "
                        "RETURNING id, user_id, created_at, last_activity_at, turn_count"
                    ),
                    {"u": user_id},
                )
            ).one()
        return Conversation(*row)

    async def get_owned(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> Conversation | None:
        """Returns the conversation only if ``user_id`` owns it; otherwise None (no oracle)."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT id, user_id, created_at, last_activity_at, turn_count "
                        "FROM conversation WHERE id = :c AND user_id = :u"
                    ),
                    {"c": conversation_id, "u": user_id},
                )
            ).one_or_none()
        return Conversation(*row) if row else None

    async def touch(self, conversation_id: uuid.UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE conversation SET turn_count = turn_count + 1, last_activity_at = now() "
                    "WHERE id = :c"
                ),
                {"c": conversation_id},
            )
