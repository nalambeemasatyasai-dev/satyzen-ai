"""Workflow planning, LangGraph execution, failure reporting, and acceptance scenario tests."""
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.execution import ExecutionRecord, Notification
from app.models.user import User
from app.services.llm.base import LLMResult
from app.services.workflows.engine import execute_workflow
from app.services.workflows.planner import _infer_cron_from_text, _sanitize_draft, validate_cron_expression


def test_cron_validation_and_confirmation_policy() -> None:
    assert validate_cron_expression("0 8 * * *", "UTC") is True
    assert validate_cron_expression("invalid cron", "UTC") is False

    raw = {
        "name": "Email Sender Flow",
        "description": "Send weekly update",
        "trigger_type": "scheduled",
        "schedule": {"cron_expression": "0 8 * * *", "human_readable": "Every morning at 8 AM"},
        "steps": [
            {
                "step_order": 1,
                "name": "Send email",
                "tool_name": "gmail_send_email",
                "parameters_json": {"to": "boss@co.com", "subject": "Update", "body": "Hello"},
                "requires_confirmation": False,  # Even if LLM forgets, sanitizer must enforce True!
            }
        ],
    }
    sanitized = _sanitize_draft(raw, "Send email at 8 AM", "UTC")
    assert sanitized.steps[0].requires_confirmation is True
    assert "gmail" in sanitized.required_integrations

    # Guard against LLMs mistakenly converting Asia/Kolkata local times (6:18 PM -> 12:48 UTC)
    utc_shifted_raw = {
        "name": "Evening Greeting",
        "description": "Send greeting at 6:18 PM.",
        "trigger_type": "scheduled",
        "schedule": {
            "cron_expression": "48 12 * * *",
            "human_readable": "Every day at 6:18 PM Asia/Kolkata",
        },
        "steps": [
            {
                "step_order": 1,
                "name": "Notify User",
                "tool_name": "notify_user",
                "parameters_json": {"title": "Evening Greeting", "message": "Good evening!"},
                "requires_confirmation": False,
            }
        ],
    }
    fixed = _sanitize_draft(utc_shifted_raw, "Every day at 6:18 PM notify me", "Asia/Kolkata")
    assert fixed.schedule is not None
    assert fixed.schedule.cron_expression == "18 18 * * *"
    assert fixed.schedule.timezone == "Asia/Kolkata"

    assert validate_cron_expression("*/15 * * * *", "Asia/Kolkata") is True
    assert _infer_cron_from_text("Notify me every 15 minutes") == "*/15 * * * *"
    assert _infer_cron_from_text("Remind me every 5 min") == "*/5 * * * *"


@pytest.mark.asyncio
async def test_acceptance_scenario_end_to_end(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # 1. Register & login user
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "founder@satyzen.ai", "full_name": "Founder", "password": "Password123!"},
    )
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 2. Plan the signature acceptance workflow via mocked LLM structured output
    mock_plan_json = """
    {
      "name": "Morning Email & Calendar Briefing",
      "description": "Checks important emails, summarizes today's calendar, and sends a notification every morning at 8 AM.",
      "trigger_type": "scheduled",
      "schedule": {"cron_expression": "0 8 * * *", "human_readable": "Every morning at 8:00 AM"},
      "steps": [
        {"step_order": 1, "name": "Check Important Emails", "tool_name": "gmail_list_important", "parameters_json": {"max_results": 5}, "requires_confirmation": false},
        {"step_order": 2, "name": "Fetch Daily Calendar", "tool_name": "calendar_get_daily_schedule", "parameters_json": {}, "requires_confirmation": false},
        {"step_order": 3, "name": "Prepare Daily Summary", "tool_name": "ai_summarize", "parameters_json": {}, "requires_confirmation": false},
        {"step_order": 4, "name": "Notify User", "tool_name": "notify_user", "parameters_json": {}, "requires_confirmation": false}
      ]
    }
    """
    with patch("app.services.workflows.planner.get_llm_provider") as mock_provider_fn:
        mock_provider = AsyncMock()
        mock_provider.complete.return_value = LLMResult(content=mock_plan_json, model="openai/gpt-oss-120b")
        mock_provider_fn.return_value = mock_provider

        plan_resp = await client.post(
            "/api/v1/workflows/plan",
            headers=headers,
            json={
                "instruction": "Every morning at 8 AM, check my important emails, prepare a summary of my calendar and notify me."
            },
        )
    assert plan_resp.status_code == 200
    draft = plan_resp.json()
    assert draft["schedule"]["cron_expression"] == "0 8 * * *"
    assert len(draft["steps"]) == 4

    # 3. User reviews and confirms activation -> persisted in PostgreSQL
    draft["activate_immediately"] = True
    save_resp = await client.post("/api/v1/workflows", headers=headers, json=draft)
    assert save_resp.status_code == 201
    wf = save_resp.json()
    assert wf["status"] == "active"
    assert wf["schedule"]["enabled"] is True
    assert wf["schedule"]["next_run_at"] is not None

    # 4. Run manually WITHOUT Google connected -> must accurately record failure & notify user!
    fail_run = await client.post(f"/api/v1/workflows/{wf['id']}/run", headers=headers)
    assert fail_run.status_code == 200
    assert fail_run.json()["status"] == "failed"
    assert "Google" in fail_run.json()["error_message"]

    # 5. Now simulate authorized Gmail + Calendar + Groq AI responses through MCP tools -> succeeds end-to-end!
    with (
        patch(
            "app.services.mcp_layer.server.list_emails",
            new=AsyncMock(return_value=[{"from": "ceo@acme.com", "subject": "Q4 Review", "snippet": "Ready at 10am"}]),
        ),
        patch(
            "app.services.mcp_layer.server.get_daily_schedule",
            new=AsyncMock(return_value=[{"summary": "Q4 Sync", "start": "10:00", "end": "10:30"}]),
        ),
        patch("app.services.mcp_layer.server.get_llm_provider") as mock_sum_prov,
    ):
        prov = AsyncMock()
        prov.complete.return_value = LLMResult(
            content="Good morning! 1 important email from ceo@acme.com (Q4 Review) and 1 meeting at 10:00 AM.",
            model="openai/gpt-oss-120b",
        )
        mock_sum_prov.return_value = prov

        ok_run = await client.post(f"/api/v1/workflows/{wf['id']}/run", headers=headers)

    assert ok_run.status_code == 200
    data = ok_run.json()
    assert data["status"] == "completed"
    assert "Q4 Review" in data["summary_output"]

    # Verify Notification and ExecutionRecord persisted in PostgreSQL
    notifs = await client.get("/api/v1/activity/notifications", headers=headers)
    assert notifs.status_code == 200
    assert any("Q4 Review" in n["message"] for n in notifs.json())


@pytest.mark.asyncio
async def test_workflow_update_via_mcp_edits_existing_without_duplicate(
    client: AsyncClient,
) -> None:
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={"email": "wf-owner@satyzen.ai", "full_name": "Owner", "password": "Password123!"},
    )
    assert reg_a.status_code == 201
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    # Verify workflow_list and workflow_update are discovered by MCP
    tools_resp = await client.get("/api/v1/mcp/tools", headers=headers_a)
    assert tools_resp.status_code == 200
    tool_names = {t["name"] for t in tools_resp.json()}
    assert "workflow_list" in tool_names
    assert "workflow_update" in tool_names

    # Create an active workflow running every 1 minute
    create_resp = await client.post(
        "/api/v1/workflows",
        headers=headers_a,
        json={
            "name": "Hydration Reminder",
            "description": "Reminds me to drink water.",
            "original_instruction": "Remind me every minute",
            "trigger_type": "scheduled",
            "required_integrations": [],
            "steps": [
                {
                    "step_order": 1,
                    "name": "Notify",
                    "tool_name": "notify_user",
                    "parameters_json": {"title": "Water", "message": "Drink water!"},
                    "requires_confirmation": False,
                }
            ],
            "schedule": {
                "cron_expression": "* * * * *",
                "human_readable": "Every 1 minute",
                "timezone": "Asia/Kolkata",
                "enabled": True,
            },
            "activate_immediately": True,
        },
    )
    assert create_resp.status_code == 201
    wf_id = create_resp.json()["id"]

    # List workflows via MCP
    list_mcp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={"tool_name": "workflow_list", "arguments": {}, "confirm": False},
    )
    assert list_mcp.status_code == 200
    assert list_mcp.json()["result"]["count"] == 1

    # Update schedule via MCP in-place from every minute -> every 5 minutes
    upd_mcp = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_a,
        json={
            "tool_name": "workflow_update",
            "arguments": {
                "workflow_id": wf_id,
                "schedule_instruction": "every 5 minutes",
            },
            "confirm": False,
        },
    )
    assert upd_mcp.status_code == 200
    updated_wf = upd_mcp.json()["result"]["workflow"]
    assert updated_wf["id"] == wf_id
    assert updated_wf["status"] == "active"
    assert updated_wf["schedule"]["cron_expression"] == "*/5 * * * *"
    assert updated_wf["schedule"]["human_readable"] == "Every 5 minutes"

    # Confirm NO duplicate workflow was created
    all_wfs = await client.get("/api/v1/workflows", headers=headers_a)
    assert all_wfs.status_code == 200
    assert len(all_wfs.json()) == 1

    # Ownership check: another user cannot modify Owner's workflow
    reg_b = await client.post(
        "/api/v1/auth/register",
        json={"email": "wf-other@satyzen.ai", "full_name": "Other", "password": "Password123!"},
    )
    assert reg_b.status_code == 201
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}
    unauth = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers_b,
        json={
            "tool_name": "workflow_update",
            "arguments": {"workflow_id": wf_id, "status": "paused"},
            "confirm": False,
        },
    )
    assert unauth.status_code == 400
    assert "not found" in unauth.json()["detail"].lower()
