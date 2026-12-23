"""Groq API LLM provider using live GroqCloud model discovery, async streaming, and tool calling."""
import json
import logging
import re
import time
from typing import Any, AsyncIterator, Optional

import httpx
from groq import APIConnectionError, APIStatusError, AsyncGroq, AuthenticationError, RateLimitError

from app.core.config import get_settings
from app.services.llm.base import LLMConfigurationError, LLMProvider, LLMResult, StreamDelta

logger = logging.getLogger(__name__)

GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
MODEL_CACHE_TTL_SECONDS = 120.0

# Non-chat / guardrail model identifiers excluded from chat-completion selection
_NON_CHAT_KEYWORDS = ("whisper", "orpheus", "prompt-guard", "llama-guard", "safeguard", "tts")


def _format_display_name(raw_id: str, raw_name: Optional[str]) -> str:
    """Turn Groq's model metadata name into a clean UI display label while retaining raw ID."""
    if raw_name and raw_name.strip():
        name = raw_name.strip()
        # Normalize names like 'Qwen/Qwen3.8-27B' -> 'Qwen 3.8 27B'
        if "/" in name:
            name = name.split("/", 1)[-1]
        return name.replace("Qwen3.8-", "Qwen 3.8 ")
    tail = raw_id.split("/", 1)[-1]
    return tail.replace("-", " ").title()


def _is_chat_completion_model(raw: dict[str, Any]) -> bool:
    """Filter Groq `/openai/v1/models` entries to active, text chat-completion assistant models."""
    if not raw.get("active", True):
        return False

    model_id = str(raw.get("id") or "").strip()
    name = str(raw.get("name") or "")
    if not model_id:
        return False

    combined = f"{model_id} {name}".lower()
    if any(kw in combined for kw in _NON_CHAT_KEYWORDS):
        return False

    in_mods = [str(m).lower() for m in (raw.get("input_modalities") or ["text"])]
    out_mods = [str(m).lower() for m in (raw.get("output_modalities") or ["text"])]
    if "text" not in in_mods or "text" not in out_mods:
        return False

    ctx = int(raw.get("context_window") or raw.get("context_length") or 0)
    if ctx and ctx < 2048:
        return False

    return True


class GroqProvider(LLMProvider):
    """Official Groq API implementation with dynamic `/openai/v1/models` discovery."""

    provider_name = "groq"

    def __init__(self) -> None:
        self.settings = get_settings()
        self._cached_models: Optional[list[dict[str, Any]]] = None
        self._cache_expires_at: float = 0.0
        self._cached_for_key: str = ""

    def is_configured(self) -> bool:
        return self.settings.is_groq_configured

    def _get_client(self) -> AsyncGroq:
        if not self.is_configured():
            raise LLMConfigurationError(
                "GROQ_API_KEY is not configured. Get an API key at https://console.groq.com/keys "
                "and add it to backend/.env."
            )
        return AsyncGroq(api_key=self.settings.groq_api_key.strip(), max_retries=0)

    async def fetch_models(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Query Groq's `/openai/v1/models` endpoint and filter to active chat models."""
        if not self.is_configured():
            raise LLMConfigurationError(
                "GROQ_API_KEY is not configured. Add it to backend/.env to load available Groq models."
            )

        api_key = self.settings.groq_api_key.strip()
        now = time.monotonic()
        if (
            not force_refresh
            and self._cached_models is not None
            and self._cached_for_key == api_key
            and now < self._cache_expires_at
        ):
            return list(self._cached_models)

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    GROQ_MODELS_URL,
                    headers={"Authorization": f"Bearer {api_key}"},
                )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Unable to reach Groq models API: {exc}") from exc

        if resp.status_code == 401:
            raise LLMConfigurationError("Invalid GROQ_API_KEY. Please verify your key in backend/.env.")
        if resp.status_code >= 400:
            raise RuntimeError(f"Groq models API returned HTTP {resp.status_code}: {resp.text[:300]}")

        payload = resp.json()
        raw_items = payload.get("data") or []
        discovered: list[dict[str, Any]] = []

        for raw in raw_items:
            if not _is_chat_completion_model(raw):
                continue
            model_id = str(raw["id"]).strip()
            features = {str(f).lower() for f in (raw.get("supported_features") or [])}
            discovered.append(
                {
                    "id": model_id,
                    "label": _format_display_name(model_id, raw.get("name")),
                    "provider": "groq",
                    "owned_by": raw.get("owned_by"),
                    "context_window": raw.get("context_window") or raw.get("context_length"),
                    "supports_tools": "tools" in features,
                    "supports_json_mode": ("json_mode" in features) or ("structured_outputs" in features),
                    "supports_streaming": True,
                    "configured": True,
                }
            )

        # Rank tool+json capable & larger-context models cleanly, with configured default first
        configured_default = (self.settings.groq_default_model or "").strip()
        discovered.sort(
            key=lambda m: (
                0 if m["id"] == configured_default else 1,
                0 if m["supports_tools"] else 1,
                0 if m["supports_json_mode"] else 1,
                -(int(m.get("context_window") or 0)),
                m["id"],
            )
        )

        # Mark single active default (either configured default if available, else top capable model)
        default_assigned = False
        for m in discovered:
            if m["id"] == configured_default and not default_assigned:
                m["is_default"] = True
                default_assigned = True
            else:
                m["is_default"] = False
        if not default_assigned and discovered:
            discovered[0]["is_default"] = True

        self._cached_models = discovered
        self._cached_for_key = api_key
        self._cache_expires_at = now + MODEL_CACHE_TTL_SECONDS
        return list(discovered)

    async def _resolve_model(self, model: Optional[str]) -> str:
        """Resolve a model against live discovered Groq models so unavailable IDs never get called."""
        available = await self.fetch_models()
        if not available:
            raise RuntimeError("No active chat-completion models were returned by your Groq account.")

        available_ids = {m["id"] for m in available}
        if model and model.strip():
            candidate = model.strip()
            if candidate in available_ids:
                return candidate
            logger.warning("Model '%s' is not available on Groq account; falling back to default.", candidate)

        configured_default = (self.settings.groq_default_model or "").strip()
        if configured_default in available_ids:
            return configured_default
        default_entry = next((m for m in available if m.get("is_default")), available[0])
        return default_entry["id"]

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> LLMResult:
        client = self._get_client()
        chosen_model = await self._resolve_model(model)
        kwargs: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = await client.chat.completions.create(**kwargs)
        except AuthenticationError as exc:
            raise LLMConfigurationError("Invalid GROQ_API_KEY. Please verify your key in backend/.env.") from exc
        except RateLimitError as exc:
            retry_hint = re.search(r"try again in ([0-9.]+s)", str(exc), re.I)
            wait_str = f" (try again in {retry_hint.group(1)})" if retry_hint else ""
            raise RuntimeError(f"Groq rate limit reached{wait_str}. Please wait a moment and retry.") from exc
        except (APIConnectionError, APIStatusError) as exc:
            raise RuntimeError(f"Groq API error: {exc}") from exc

        msg = response.choices[0].message
        parsed_tools: list[dict[str, Any]] = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                parsed_tools.append(
                    {
                        "id": tc.id,
                        "name": tc.function.name,
                        "arguments": args,
                        "raw_arguments": tc.function.arguments or "{}",
                    }
                )
        return LLMResult(content=msg.content or "", tool_calls=parsed_tools, model=chosen_model)

    async def stream(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        client = self._get_client()
        chosen_model = await self._resolve_model(model)
        kwargs: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        try:
            stream_resp = await client.chat.completions.create(**kwargs)
        except AuthenticationError as exc:
            raise LLMConfigurationError("Invalid GROQ_API_KEY. Please verify your key in backend/.env.") from exc
        except RateLimitError as exc:
            retry_hint = re.search(r"try again in ([0-9.]+s)", str(exc), re.I)
            wait_str = f" (try again in {retry_hint.group(1)})" if retry_hint else ""
            raise RuntimeError(f"Groq rate limit reached{wait_str}. Please wait a moment and retry.") from exc
        except (APIConnectionError, APIStatusError) as exc:
            raise RuntimeError(f"Groq API error: {exc}") from exc

        tool_acc: dict[int, dict[str, str]] = {}
        finish_reason: Optional[str] = None

        async for chunk in stream_resp:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if choice.finish_reason:
                finish_reason = choice.finish_reason

            if delta.content:
                yield StreamDelta(text=delta.content, model=chosen_model)

            if delta.tool_calls:
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in tool_acc:
                        tool_acc[idx] = {"id": "", "name": "", "arguments": ""}
                    if tc_delta.id:
                        tool_acc[idx]["id"] += tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            tool_acc[idx]["name"] += tc_delta.function.name
                        if tc_delta.function.arguments:
                            tool_acc[idx]["arguments"] += tc_delta.function.arguments

        finalized_tools: list[dict[str, Any]] = []
        for idx in sorted(tool_acc.keys()):
            entry = tool_acc[idx]
            try:
                args = json.loads(entry["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            finalized_tools.append(
                {
                    "id": entry["id"],
                    "name": entry["name"],
                    "arguments": args,
                    "raw_arguments": entry["arguments"] or "{}",
                }
            )

        yield StreamDelta(
            tool_calls=finalized_tools,
            finish_reason=finish_reason or "stop",
            model=chosen_model,
        )
