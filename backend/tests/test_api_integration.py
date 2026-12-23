"""End-to-end API route tests across health, chat CRUD, workflows CRUD, integrations, and MCP endpoints."""
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from tests.test_dynamic_models import SAMPLE_GROQ_MODELS_PAYLOAD, _mock_httpx_models_response


@pytest.mark.asyncio
async def test_health_and_full_crud_routes(client: AsyncClient) -> None:
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json()["database"] == "connected"

    mock_resp = _mock_httpx_models_response(SAMPLE_GROQ_MODELS_PAYLOAD)
    with patch("app.services.llm.groq_provider.httpx.AsyncClient") as mock_http:
        mock_http.return_value.__aenter__.return_value.get = AsyncMock(return_value=mock_resp)
        from app.services.llm.registry import _groq_provider

        _groq_provider._cached_models = None

        # Register & check default model
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": "e2e@satyzen.ai", "full_name": "E2E Tester", "password": "Password123!"},
        )
        assert reg.status_code == 201
        assert reg.json()["user"]["preferred_model"] == "openai/gpt-oss-120b"
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # Supported model list & validation
        models_resp = await client.get("/api/v1/models", headers=headers)
        assert models_resp.status_code == 200
        model_ids = [m["id"] for m in models_resp.json()["models"]]
        assert "openai/gpt-oss-120b" in model_ids
        assert "openai/gpt-oss-20b" in model_ids
        assert "qwen/qwen3.8-27b" in model_ids

        bad_pref = await client.patch(
            "/api/v1/auth/me",
            headers=headers,
            json={"preferred_model": "llama-3.3-70b-versatile"},
        )
        assert bad_pref.status_code == 422

        # Update user preferences with valid model
        patch_me = await client.patch(
            "/api/v1/auth/me",
            headers=headers,
            json={"timezone": "Asia/Kolkata", "theme": "light", "preferred_model": "openai/gpt-oss-20b"},
        )
        assert patch_me.status_code == 200
        assert patch_me.json()["timezone"] == "Asia/Kolkata"
        assert patch_me.json()["theme"] == "light"
        assert patch_me.json()["preferred_model"] == "openai/gpt-oss-20b"

        # Reject unsupported model on conversation creation
        bad_conv = await client.post(
            "/api/v1/chat/conversations",
            headers=headers,
            json={"title": "Bad Model Chat", "model_name": "llama-3.3-70b-versatile"},
        )
        assert bad_conv.status_code == 422

        # Conversation CRUD
        c_resp = await client.post(
            "/api/v1/chat/conversations", headers=headers, json={"title": "Initial Chat"}
        )
        assert c_resp.status_code == 201
        conv_id = c_resp.json()["id"]

        r_resp = await client.patch(
            f"/api/v1/chat/conversations/{conv_id}",
            headers=headers,
            json={"title": "Renamed Chat"},
        )
        assert r_resp.status_code == 200
        assert r_resp.json()["title"] == "Renamed Chat"

        list_convs = await client.get("/api/v1/chat/conversations", headers=headers)
        assert len(list_convs.json()) == 1

    # Integrations status reports accurately (not faked as connected)
    integ_resp = await client.get("/api/v1/integrations", headers=headers)
    assert integ_resp.status_code == 200
    providers = {i["provider"]: i for i in integ_resp.json()}
    assert providers["google"]["status"] == "disconnected"

    # MCP discovery & safe stdio tool invocation via HTTP route
    mcp_tools = await client.get("/api/v1/mcp/tools", headers=headers)
    assert mcp_tools.status_code == 200
    assert any(t["name"] == "util_current_time" for t in mcp_tools.json())

    mcp_exec = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers,
        json={"tool_name": "util_current_time", "arguments": {}, "confirm": False},
    )
    assert mcp_exec.status_code == 200
    assert "utc_iso" in mcp_exec.json()["result"]

    # Unconfirmed write via HTTP MCP endpoint must return 403 Forbidden
    mcp_blocked = await client.post(
        "/api/v1/mcp/invoke",
        headers=headers,
        json={
            "tool_name": "gmail_send_email",
            "arguments": {"to": "x@y.com", "subject": "Hi", "body": "Body"},
            "confirm": False,
        },
    )
    assert mcp_blocked.status_code == 403

    # Workflow activate / pause / edit / delete
    wf_resp = await client.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "Daily Digest",
            "description": "Summarize tasks",
            "original_instruction": "Summarize my tasks every morning at 8 AM",
            "trigger_type": "scheduled",
            "required_integrations": [],
            "activate_immediately": True,
            "schedule": {
                "cron_expression": "0 8 * * *",
                "human_readable": "Every day at 8:00 AM",
                "timezone": "Asia/Kolkata",
                "enabled": True,
            },
            "steps": [
                {
                    "step_order": 1,
                    "name": "List Tasks",
                    "tool_name": "task_list",
                    "parameters_json": {},
                    "requires_confirmation": False,
                }
            ],
        },
    )
    assert wf_resp.status_code == 201
    wf_id = wf_resp.json()["id"]
    assert wf_resp.json()["status"] == "active"

    paused = await client.post(f"/api/v1/workflows/{wf_id}/pause", headers=headers)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert paused.json()["schedule"]["enabled"] is False

    resumed = await client.post(f"/api/v1/workflows/{wf_id}/activate", headers=headers)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    assert resumed.json()["schedule"]["enabled"] is True

    deleted = await client.delete(f"/api/v1/workflows/{wf_id}", headers=headers)
    assert deleted.status_code == 204
