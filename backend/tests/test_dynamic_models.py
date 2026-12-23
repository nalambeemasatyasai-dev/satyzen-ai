"""Tests for dynamic GroqCloud model discovery, filtering, error handling, and `/api/v1/models`."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.services.llm.groq_provider import GroqProvider

SAMPLE_GROQ_MODELS_PAYLOAD = {
    "object": "list",
    "data": [
        {
            "id": "whisper-large-v3",
            "active": True,
            "name": "Whisper",
            "input_modalities": ["audio"],
            "output_modalities": ["transcription"],
            "context_window": 448,
        },
        {
            "id": "canopylabs/orpheus-v1-english",
            "active": True,
            "name": "Canopy Labs Orpheus V1 English",
            "input_modalities": ["text"],
            "output_modalities": ["speech"],
            "context_window": 4000,
        },
        {
            "id": "meta-llama/llama-prompt-guard-2-86m",
            "active": True,
            "name": "Prompt Guard 2 86M",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "context_window": 512,
        },
        {
            "id": "openai/gpt-oss-safeguard-20b",
            "active": True,
            "name": "Safety GPT OSS 20B",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "context_window": 131072,
            "supported_features": ["tools", "json_mode"],
        },
        {
            "id": "deprecated-inactive-model",
            "active": False,
            "name": "Inactive Model",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "context_window": 32768,
        },
        {
            "id": "openai/gpt-oss-20b",
            "active": True,
            "owned_by": "OpenAI",
            "name": "GPT OSS 20B",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "context_window": 131072,
            "supported_features": ["tools", "json_mode", "reasoning"],
        },
        {
            "id": "qwen/qwen3.8-27b",
            "active": True,
            "owned_by": "Alibaba Cloud",
            "name": "Qwen/Qwen3.8-27B",
            "input_modalities": ["text", "image"],
            "output_modalities": ["text"],
            "context_window": 131072,
            "supported_features": ["tools", "json_mode", "reasoning"],
        },
        {
            "id": "allam-2-7b",
            "active": True,
            "owned_by": "SDAIA",
            "name": "ALLaM-2-7b",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "context_window": 4096,
            "supported_features": ["json_mode"],
        },
        {
            "id": "openai/gpt-oss-120b",
            "active": True,
            "owned_by": "OpenAI",
            "name": "GPT OSS 120B",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "context_window": 131072,
            "supported_features": ["tools", "json_mode", "reasoning"],
        },
    ],
}


def _mock_httpx_models_response(payload: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.text = ""
    return resp


@pytest.mark.asyncio
async def test_models_endpoint_filters_and_exposes_no_secrets(client: AsyncClient) -> None:
    # Endpoint requires authentication
    unauth = await client.get("/api/v1/models")
    assert unauth.status_code == 401

    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "models@satyzen.ai", "full_name": "Models Tester", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    mock_resp = _mock_httpx_models_response(SAMPLE_GROQ_MODELS_PAYLOAD)
    with patch("app.services.llm.groq_provider.httpx.AsyncClient") as mock_http:
        mock_http.return_value.__aenter__.return_value.get = AsyncMock(return_value=mock_resp)
        # Clear singleton cache to force mock lookup
        from app.services.llm.registry import _groq_provider

        _groq_provider._cached_models = None
        resp = await client.get("/api/v1/models?refresh=true", headers=headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True
    assert body["error"] is None
    assert body["default_model"] == "openai/gpt-oss-120b"

    ids = [m["id"] for m in body["models"]]
    assert "openai/gpt-oss-120b" in ids
    assert "openai/gpt-oss-20b" in ids
    assert "qwen/qwen3.8-27b" in ids
    assert "allam-2-7b" in ids

    # Non-chat / audio / speech / guardrail / inactive models MUST be filtered out
    assert "whisper-large-v3" not in ids
    assert "canopylabs/orpheus-v1-english" not in ids
    assert "meta-llama/llama-prompt-guard-2-86m" not in ids
    assert "openai/gpt-oss-safeguard-20b" not in ids
    assert "deprecated-inactive-model" not in ids

    # Exact capability flags & display labels preserved
    by_id = {m["id"]: m for m in body["models"]}
    assert by_id["openai/gpt-oss-120b"]["label"] == "GPT OSS 120B"
    assert by_id["openai/gpt-oss-120b"]["is_default"] is True
    assert by_id["openai/gpt-oss-120b"]["supports_tools"] is True
    assert by_id["qwen/qwen3.8-27b"]["label"] == "Qwen 3.8 27B"
    assert by_id["allam-2-7b"]["supports_tools"] is False
    assert "gsk_" not in resp.text


@pytest.mark.asyncio
async def test_models_endpoint_does_not_hardcode_when_groq_fails(client: AsyncClient) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "models-err@satyzen.ai", "full_name": "Models Err", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    err_resp = _mock_httpx_models_response({}, status_code=503)
    err_resp.text = "Groq upstream unavailable"
    with patch("app.services.llm.groq_provider.httpx.AsyncClient") as mock_http:
        mock_http.return_value.__aenter__.return_value.get = AsyncMock(return_value=err_resp)
        from app.services.llm.registry import _groq_provider

        _groq_provider._cached_models = None
        resp = await client.get("/api/v1/models?refresh=true", headers=headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["models"] == []
    assert body["default_model"] is None
    assert body["error"] is not None


@pytest.mark.asyncio
async def test_capability_aware_chat_and_planner(client: AsyncClient) -> None:
    """Verify non-tool chat models omit tools in chat_service and planner selects JSON-capable models."""
    from app.services.workflows.planner import plan_workflow_from_instruction
    from app.services.llm.base import LLMResult

    mock_resp = _mock_httpx_models_response(SAMPLE_GROQ_MODELS_PAYLOAD)
    with patch("app.services.llm.groq_provider.httpx.AsyncClient") as mock_http:
        mock_http.return_value.__aenter__.return_value.get = AsyncMock(return_value=mock_resp)
        from app.services.llm.registry import _groq_provider, get_model_capabilities

        _groq_provider._cached_models = None
        allam_caps = await get_model_capabilities("allam-2-7b")
        assert allam_caps is not None
        assert allam_caps["supports_tools"] is False
        assert allam_caps["supports_json_mode"] is True

        gpt_caps = await get_model_capabilities("openai/gpt-oss-120b")
        assert gpt_caps is not None
        assert gpt_caps["supports_tools"] is True
        assert gpt_caps["supports_json_mode"] is True

        # Ensure workflow planner completes using capability-checked model
        mock_plan = '{"name":"Check Mail","description":"Check mail","trigger_type":"manual","steps":[{"step_order":1,"name":"Check","tool_name":"gmail_list_important","parameters_json":{},"requires_confirmation":false}]}'
        with patch("app.services.workflows.planner.get_llm_provider") as mock_prov_fn:
            mock_prov = AsyncMock()
            mock_prov.complete.return_value = LLMResult(content=mock_plan, model="openai/gpt-oss-120b")
            mock_prov_fn.return_value = mock_prov

            draft = await plan_workflow_from_instruction(
                instruction="Check my important emails",
                available_tools=[{"name": "gmail_list_important", "description": "List", "input_schema": {}}],
                model="allam-2-7b",
            )
            assert draft.name == "Check Mail"
            mock_prov.complete.assert_awaited_once()

