"""Idempotency controls, human approval pause/resume, and task overdue tests."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution import ExecutionRecord


@pytest.mark.asyncio
async def test_idempotency_and_approval_pause_resume(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "ops@satyzen.ai", "full_name": "Ops User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Create a workflow containing a sensitive email-sending step
    wf_resp = await client.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "Send Follow-Up Email",
            "description": "Sends an email only after explicit confirmation",
            "original_instruction": "Send follow-up email to client@example.com",
            "trigger_type": "manual",
            "required_integrations": ["gmail"],
            "activate_immediately": True,
            "steps": [
                {
                    "step_order": 1,
                    "name": "Send Email",
                    "tool_name": "gmail_send_email",
                    "parameters_json": {
                        "to": "client@example.com",
                        "subject": "Follow-up",
                        "body": "Checking in on our proposal.",
                    },
                    "requires_confirmation": True,
                }
            ],
        },
    )
    assert wf_resp.status_code == 201
    wf_id = wf_resp.json()["id"]

    # Idempotency check: calling run twice with the SAME X-Idempotency-Key creates only 1 ExecutionRecord
    idem_headers = {**headers, "X-Idempotency-Key": "manual-unique-key-001"}
    r1 = await client.post(f"/api/v1/workflows/{wf_id}/run", headers=idem_headers)
    r2 = await client.post(f"/api/v1/workflows/{wf_id}/run", headers=idem_headers)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert r1.json()["status"] == "waiting_approval"

    exec_rows = (await db_session.execute(select(ExecutionRecord))).scalars().all()
    assert len(exec_rows) == 1

    # Verify ApprovalRequest was queued
    apps_resp = await client.get("/api/v1/activity/approvals", headers=headers)
    assert len(apps_resp.json()) == 1
    approval_id = apps_resp.json()[0]["id"]
    assert apps_resp.json()[0]["status"] == "pending"

    # Approve -> sends once via Gmail service
    with patch(
        "app.services.mcp_layer.server.send_approved_email",
        new=AsyncMock(return_value={"message_id": "msg_123", "status": "sent"}),
    ) as mock_send:
        dec_resp = await client.post(
            f"/api/v1/activity/approvals/{approval_id}/decide",
            headers=headers,
            json={"decision": "approve"},
        )
        assert dec_resp.status_code == 200
        assert dec_resp.json()["status"] == "executed"
        mock_send.assert_awaited_once()

    # Re-approving the same ApprovalRequest must be blocked (409 Conflict) so email is NEVER sent twice!
    replay = await client.post(
        f"/api/v1/activity/approvals/{approval_id}/decide",
        headers=headers,
        json={"decision": "approve"},
    )
    assert replay.status_code == 409


@pytest.mark.asyncio
async def test_tasks_overdue_and_completion(client: AsyncClient) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "tasks@satyzen.ai", "full_name": "Task User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    past_due = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    t1 = await client.post(
        "/api/v1/tasks",
        headers=headers,
        json={"title": "Overdue Report", "priority": "urgent", "due_at": past_due},
    )
    assert t1.status_code == 201
    assert t1.json()["is_overdue"] is True

    overdue_list = await client.get("/api/v1/tasks?overdue_only=true", headers=headers)
    assert len(overdue_list.json()) == 1

    # Complete task -> no longer overdue
    done = await client.patch(
        f"/api/v1/tasks/{t1.json()['id']}",
        headers=headers,
        json={"status": "completed"},
    )
    assert done.status_code == 200
    assert done.json()["is_overdue"] is False
    assert done.json()["completed_at"] is not None
