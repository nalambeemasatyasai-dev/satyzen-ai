"""Configurable LLM Provider abstract interface and normalized response contracts."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional


@dataclass
class StreamDelta:
    """A single chunk emitted while streaming an LLM completion."""

    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: Optional[str] = None
    model: Optional[str] = None


@dataclass
class LLMResult:
    """Normalized non-streaming LLM response."""

    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""


class LLMConfigurationError(RuntimeError):
    """Raised when the selected LLM provider is missing API credentials."""


class LLMProvider(ABC):
    """Base contract for pluggable LLM backends (Groq, OpenAI-compatible, etc.)."""

    provider_name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if valid API credentials are configured."""

    @abstractmethod
    async def fetch_models(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Dynamically retrieve active, supported chat models from the provider API."""

    @abstractmethod
    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> LLMResult:
        """Execute a single non-streaming completion request."""

    @abstractmethod
    async def stream(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        """Yield incremental text deltas and finalized tool calls."""
