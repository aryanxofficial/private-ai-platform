"""Conversation metadata endpoints (D12: no message content on the server)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from byon.api.auth import CallerDep, PlatformDep
from byon.audit.events import AuditEvent

router = APIRouter(prefix="/v1/conversations", tags=["conversations"])


class ConversationOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_activity_at: datetime
    turn_count: int


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(caller: CallerDep, svc: PlatformDep) -> ConversationOut:
    conv = await svc.conversations.create(caller.user_id)
    await svc.audit.record(
        AuditEvent(
            "conversation.created",
            request_id=caller.request_id,
            user_id=caller.user_id,
            conversation_id=conv.id,
            decision="allow",
        )
    )
    return ConversationOut(
        id=conv.id,
        created_at=conv.created_at,
        last_activity_at=conv.last_activity_at,
        turn_count=conv.turn_count,
    )


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: uuid.UUID, caller: CallerDep, svc: PlatformDep
) -> ConversationOut:
    conv = await svc.conversations.get_owned(conversation_id, caller.user_id)
    if conv is None:
        # Same answer whether it doesn't exist or belongs to someone else.
        await svc.audit.record(
            AuditEvent(
                "conversation.access",
                request_id=caller.request_id,
                user_id=caller.user_id,
                resource=f"conversation:{conversation_id}",
                decision="deny",
                reason="not_found_or_not_owner",
            )
        )
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
    return ConversationOut(
        id=conv.id,
        created_at=conv.created_at,
        last_activity_at=conv.last_activity_at,
        turn_count=conv.turn_count,
    )
