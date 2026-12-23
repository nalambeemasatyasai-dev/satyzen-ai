"""Configurable OpenAI-compatible HTTP LLM provider for future/alternative models."""
import json
from typing import Any, AsyncIterator, Optional

import httpx

from app.core.config import get_settings
from app.services.llm.base import LLMConfigurationError, LLMProvider, LLMResult, StreamDelta


class OpenAICompatibleProvider(LLMProvider):
    """Generic provider supporting OpenAI-compatible endpoints (Ollama, vLLM, OpenRouter, OpenAI)."""

    provider_name = "openai_compatible"

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(
            self.settings.openai_compatible_base_url.strip()
            and self.settings.openai_compatible_model.strip()
        )

    async def fetch_models(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        if not self.is_configured():
            return []
        model_id = self.settings.openai_compatible_model.strip()
        return [
            {
                "id": model_id,
                "label": f"Custom ({model_id})",
                "provider": "openai_compatible",
                "supports_tools": True,
                "supports_json_mode": True,
                "supports_streaming": True,
                "is_default": False,
                "configured": True,
            }
        ]

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.settings.openai_compatible_api_key.strip():
            headers["Authorization"] = f"Bearer {self.settings.openai_compatible_api_key.strip()}"
        return headers

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> LLMResult:
        if not self.is_configured():
            raise LLMConfigurationError("OPENAI_COMPATIBLE_BASE_URL and MODEL are not configured.")
        chosen = model or self.settings.openai_compatible_model.strip()
        url = f"{self.settings.openai_compatible_base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": chosen,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, json=payload, headers=self._headers())
            resp.raise_for_status()
            data = resp.json()

        msg = data["choices"][0]["message"]
        parsed_tools: list[dict[str, Any]] = []
        for tc in msg.get("tool_calls") or []:
            raw = tc["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                args = {}
            parsed_tools.append(
                {
                    "id": tc["id"],
                    "name": tc["function"]["name"],
                    "arguments": args,
                    "raw_arguments": raw,
                }
            )
        return LLMResult(content=msg.get("content") or "", tool_calls=parsed_tools, model=chosen)

    async def stream(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        result = await self.complete(messages=messages, model=model, tools=tools, temperature=temperature)
        if result.content:
            yield StreamDelta(text=result.content, model=result.model)
        yield StreamDelta(tool_calls=result.tool_calls, finish_reason="stop", model=result.model)
