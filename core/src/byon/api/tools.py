"""Tool endpoints. Listing is always on; direct invocation is behind
BYON_ENABLE_TOOL_API (on in dev) and uses exactly the same gate as the orchestrator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request, status
from pydantic import BaseModel

from byon.api.auth import CallerDep, PlatformDep
from byon.tools.presentation import present
from byon.tools.registry import llm_schema
from byon.tools.service import ToolCallError, ToolContext

router = APIRouter(prefix="/v1/tools", tags=["tools"])


class ToolOut(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


class ToolResultOut(BaseModel):
    tool: str
    title: str
    columns: list[str]
    labels: list[str]
    formats: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool


@router.get("", response_model=list[ToolOut])
async def list_tools(caller: CallerDep, svc: PlatformDep) -> list[ToolOut]:
    return [
        ToolOut(name=t.name, description=t.description, parameters=llm_schema(t))
        for t in svc.tools.visible(caller.principal)
    ]


@router.post("/{name}/invoke", response_model=ToolResultOut)
async def invoke_tool(
    name: str,
    caller: CallerDep,
    svc: PlatformDep,
    request: Request,
    args: dict[str, Any] = Body(default_factory=dict),  # noqa: B008
) -> ToolResultOut:
    if not request.app.state.settings.enable_tool_api:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    ctx = ToolContext(caller.principal, caller.user_id, caller.request_id)
    try:
        result = await svc.tools.invoke(name, args, ctx)
    except ToolCallError as exc:
        raise HTTPException(exc.status, exc.public) from None
    tool = svc.tools.registry.get(name)
    if tool is None:  # invoke() succeeded, so this can't happen
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "internal error")
    shown = present(tool, {}, result.columns, result.rows, result.truncated, "")
    return ToolResultOut(
        tool=name,
        title=shown.title,
        labels=shown.labels,
        formats=shown.formats,
        columns=result.columns,
        rows=result.rows,
        row_count=len(result.rows),
        truncated=result.truncated,
    )
