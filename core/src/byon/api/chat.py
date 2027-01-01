"""POST /v1/chat: streams the orchestrator's events as SSE (docs/api/chat-events.md)."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal

import structlog
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from byon.api.auth import CallerDep, PlatformDep
from byon.audit.events import AuditEvent
from byon.orchestrator.pipeline import MAX_MESSAGE_CHARS
from byon.tools.service import ToolContext

router = APIRouter(prefix="/v1", tags=["chat"])
log = structlog.get_logger("byon.chat")


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=MAX_MESSAGE_CHARS)


class ChatIn(BaseModel):
    conversation_id: uuid.UUID | None = None
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=20)


def sse(event: dict[str, Any]) -> bytes:
    kind = event["type"]
    payload = {k: v for k, v in event.items() if k != "type"}
    return (
        f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n".encode()
    )


@router.post("/chat")
async def chat(body: ChatIn, caller: CallerDep, svc: PlatformDep) -> StreamingResponse:
    if body.conversation_id is None:
        conversation = await svc.conversations.create(caller.user_id)
    else:
        found = await svc.conversations.get_owned(body.conversation_id, caller.user_id)
        if found is None:
            await svc.audit.record(
                AuditEvent(
                    "conversation.access",
                    request_id=caller.request_id,
                    user_id=caller.user_id,
                    resource=f"conversation:{body.conversation_id}",
                    decision="deny",
                    reason="not_found_or_not_owner",
                )
            )
            raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
        conversation = found
    await svc.conversations.touch(conversation.id)
    ctx = ToolContext(caller.principal, caller.user_id, caller.request_id, conversation.id)
    history = [{"role": t.role, "text": t.text} for t in body.history]

    async def stream() -> AsyncIterator[bytes]:
        try:
            async for event in svc.orchestrator.handle(ctx, body.message, history):
                yield sse(event)
        except Exception:
            # Never leak internals mid-stream; the request ID links to logs and audit.
            log.exception("chat.failed")
            yield sse({"type": "error", "message": "The request failed."})
            yield sse({"type": "done"})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
