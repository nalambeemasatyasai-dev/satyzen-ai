"""Tests for task status updates, MCP task_update tool, reopening, invalid IDs, and ownership checks."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.user import User
from app.services.mcp_layer.manager import MCPManager


@pytest.mark.asyncio
async def test_task_completion_and_reopening_via_api_and_mcp(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # 1. Register Owner (Alice)
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={"email": "task-owner@satyzen.ai", "full_name": "Alice", "password": "Password123!"},
    )
    assert reg_a.status_code == 201
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    # Verify task_update is exposed in MCP tool discovery
    mcp_tools = await client.get("/api/v1/mcp/tools", headers=headers_a)
    assert mcp_tools.status_code == 200
    assert any(t["name"] == "task_update" for t in mcp_tools.json())

    # 2. Create an overdue task via MCP tool `task_create`
    past_due = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    created_resp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_create",
            "arguments": {"title": "Submit quarterly report", "priority": "high", "due_at": past_due},
            "confirm": False,
        },
    )
    assert created_resp.status_code == 200
    created_task = created_resp.json()["result"]
    task_id = created_task["id"]
    assert created_task["status"] == "pending"
    assert created_task["is_overdue"] is True
    assert created_task["completed_at"] is None

    # 3. Move to in_progress via MCP tool `task_update`
    in_prog_resp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": task_id, "status": "in_progress"},
            "confirm": False,
        },
    )
    assert in_prog_resp.status_code == 200
    in_prog_data = in_prog_resp.json()["result"]
    assert in_prog_data["updated"] is True
    assert in_prog_data["task"]["status"] == "in_progress"
    assert in_prog_data["task"]["completed_at"] is None

    # 4. Mark completed via MCP tool `task_update` & confirm DB state
    comp_resp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": task_id, "status": "completed"},
            "confirm": False,
        },
    )
    assert comp_resp.status_code == 200
    comp_data = comp_resp.json()["result"]
    assert comp_data["updated"] is True
    assert comp_data["task"]["status"] == "completed"
    assert comp_data["task"]["completed_at"] is not None
    assert comp_data["task"]["is_overdue"] is False

    # Confirm GET /tasks?status=completed reflects the DB update
    listed_completed = await client.get("/api/v1/tasks?status=completed", headers=headers_a)
    assert listed_completed.status_code == 200
    assert len(listed_completed.json()) == 1
    assert listed_completed.json()[0]["id"] == task_id

    # 5. Reopen completed task back to pending via MCP tool `task_update`
    reopen_resp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": task_id, "status": "pending"},
            "confirm": False,
        },
    )
    assert reopen_resp.status_code == 200
    reopen_task = reopen_resp.json()["result"]["task"]
    assert reopen_task["status"] == "pending"
    assert reopen_task["completed_at"] is None
    assert reopen_task["is_overdue"] is True

    # 6. Also verify REST PATCH /tasks/{id} works with pending -> in_progress -> completed
    patch_resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=headers_a,
        json={"status": "completed"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "completed"
    assert patch_resp.json()["completed_at"] is not None


@pytest.mark.asyncio
async def test_task_update_invalid_ids_and_unauthorized_access(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Register Owner (Alice) & Intruder (Bob)
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice-tasks@satyzen.ai", "full_name": "Alice", "password": "Password123!"},
    )
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register",
        json={"email": "bob-tasks@satyzen.ai", "full_name": "Bob", "password": "Password123!"},
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # Alice creates a task
    t_resp = await client.post(
        "/api/v1/tasks",
        headers=headers_a,
        json={"title": "Confidential Task", "priority": "medium"},
    )
    assert t_resp.status_code == 201
    alice_task_id = t_resp.json()["id"]

    # Invalid malformed UUID via MCP must fail safely (never simulate success)
    bad_uuid_mcp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": "not-a-valid-uuid", "status": "completed"},
            "confirm": False,
        },
    )
    assert bad_uuid_mcp.status_code == 400
    assert "Invalid task_id" in bad_uuid_mcp.json()["detail"]

    # Non-existent UUID via MCP & REST must fail cleanly
    missing_id = str(uuid.uuid4())
    missing_mcp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": missing_id, "status": "completed"},
            "confirm": False,
        },
    )
    assert missing_mcp.status_code == 400
    assert "not found" in missing_mcp.json()["detail"].lower()

    missing_rest = await client.patch(
        f"/api/v1/tasks/{missing_id}",
        headers=headers_a,
        json={"status": "completed"},
    )
    assert missing_rest.status_code == 404

    # Invalid status value rejected
    bad_status_mcp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": alice_task_id, "status": "bogus_status"},
            "confirm": False,
        },
    )
    assert bad_status_mcp.status_code == 400

    # Unauthorized: Bob CANNOT update Alice's task via REST OR via MCP
    bob_rest = await client.patch(
        f"/api/v1/tasks/{alice_task_id}",
        headers=headers_b,
        json={"status": "completed"},
    )
    assert bob_rest.status_code == 404

    bob_mcp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_b,
        json={
            "tool_name": "task_update",
            "arguments": {"task_id": alice_task_id, "status": "completed"},
            "confirm": False,
        },
    )
    assert bob_mcp.status_code == 400
    assert "not found" in bob_mcp.json()["detail"].lower()

    # Spoofed user_id in MCP arguments MUST be ignored & blocked by server-side ownership enforcement
    mgr = MCPManager()
    alice_user_id = reg_a.json()["user"]["id"]
    bob_user_id = uuid.UUID(reg_b.json()["user"]["id"])
    with pytest.raises(RuntimeError, match="not found"):
        await mgr.invoke_tool(
            db=db_session,
            user_id=bob_user_id,
            tool_name="task_update",
            arguments={
                "user_id": alice_user_id,
                "task_id": alice_task_id,
                "status": "completed",
            },
        )

    # Verify Alice's task remained pending in PostgreSQL!
    alice_check = await client.get("/api/v1/tasks", headers=headers_a)
    assert alice_check.status_code == 200
    assert alice_check.json()[0]["status"] == "pending"
