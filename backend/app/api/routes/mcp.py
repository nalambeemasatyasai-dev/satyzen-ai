"""MCP discovery and backend-validated tool invocation endpoints."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.activity import McpToolInvokeRequest, McpToolResponse
from app.services.mcp_layer.manager import (
    ToolPermissionError,
    ToolValidationError,
    mcp_manager,
)

router = APIRouter(prefix="/mcp", tags=["MCP"])


@router.get("/tools", response_model=list[McpToolResponse])
async def list_mcp_tools(
    _: Annotated[User, Depends(get_current_user)],
) -> list[McpToolResponse]:
    tools = await mcp_manager.discover_tools(include_stdio=True)
    return [
        McpToolResponse(
            name=t.name,
            server_name=t.server_name,
            description=t.description,
            input_schema=t.input_schema,
            permission_scope=t.permission_scope,
            requires_confirmation=t.requires_confirmation,
        )
        for t in tools
    ]


@router.post("/invoke")
async def invoke_mcp_tool(
    payload: McpToolInvokeRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        result = await mcp_manager.invoke_tool(
            db=db,
            user_id=current_user.id,
            tool_name=payload.tool_name,
            arguments=payload.arguments,
            confirmed=payload.confirm,
        )
        return {"tool_name": payload.tool_name, "status": "completed", "result": result}
    except ToolPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ToolValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
