"""Genuine MCP protocol tests: tool discovery, schema validation, permission gates, and stdio transport."""
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.user import User
from app.services.mcp_layer.manager import (
    MCPManager,
    ToolPermissionError,
    ToolValidationError,
)


@pytest.mark.asyncio
async def test_mcp_discovery_strips_user_id_and_includes_stdio() -> None:
    mgr = MCPManager()
    tools = await mgr.discover_tools(include_stdio=True)
    names = {t.name for t in tools}

    assert "gmail_list_important" in names
    assert "gmail_send_email" in names
    assert "calendar_get_daily_schedule" in names
    assert "calendar_create_event" in names
    assert "task_create" in names
    assert "util_current_time" in names
    assert "util_next_cron_run" in names

    # Internal user_id must NEVER be exposed in public schemas
    for t in tools:
        props = t.input_schema.get("properties", {})
        assert "user_id" not in props

    send_tool = next(t for t in tools if t.name == "gmail_send_email")
    assert send_tool.requires_confirmation is True


@pytest.mark.asyncio
async def test_mcp_stdio_execution_and_validation(db_session: AsyncSession) -> None:
    mgr = MCPManager()
    user_id = uuid.uuid4()

    # Genuine JSON-RPC stdio invocation
    cron_res = await mgr.invoke_tool(
        db=db_session,
        user_id=user_id,
        tool_name="util_next_cron_run",
        arguments={"cron_expression": "0 8 * * *", "timezone_name": "UTC"},
    )
    assert cron_res["valid"] is True
    assert cron_res["next_run_iso"] is not None

    # Invalid arguments must trigger ToolValidationError
    with pytest.raises(ToolValidationError):
        await mgr.invoke_tool(
            db=db_session,
            user_id=user_id,
            tool_name="task_create",
            arguments={},  # missing required 'title'
        )


@pytest.mark.asyncio
async def test_mcp_permission_gate_blocks_unconfirmed_writes(db_session: AsyncSession) -> None:
    user = User(
        email="mcp@satyzen.ai",
        full_name="MCP Tester",
        hashed_password=hash_password("Pass1234!"),
    )
    db_session.add(user)
    await db_session.commit()

    mgr = MCPManager()
    with pytest.raises(ToolPermissionError):
        await mgr.invoke_tool(
            db=db_session,
            user_id=user.id,
            tool_name="gmail_send_email",
            arguments={"to": "someone@example.com", "subject": "Hi", "body": "Test"},
            confirmed=False,
        )

    # Safe non-write MCP tool executes cleanly
    created = await mgr.invoke_tool(
        db=db_session,
        user_id=user.id,
        tool_name="task_create",
        arguments={"title": "Verify MCP task tool", "priority": "high"},
        confirmed=False,
    )
    assert created["title"] == "Verify MCP task tool"
    assert created["priority"] == "high"
