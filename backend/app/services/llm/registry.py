"""Dynamic LLM provider registry, model discovery catalog, and capability checks."""
import logging
from typing import Any, Optional

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.services.llm.base import LLMConfigurationError, LLMProvider
from app.services.llm.groq_provider import GroqProvider
from app.services.llm.openai_compatible import OpenAICompatibleProvider

logger = logging.getLogger(__name__)

# Shared singleton instances preserve short-TTL model cache cleanly
_groq_provider = GroqProvider()
_custom_provider = OpenAICompatibleProvider()


def get_llm_provider(provider_override: str | None = None) -> LLMProvider:
    """Return the configured LLM provider instance."""
    settings = get_settings()
    selected = (provider_override or settings.llm_provider).strip().lower()
    if selected == "openai_compatible":
        return _custom_provider
    return _groq_provider


async def fetch_models_catalog(force_refresh: bool = False) -> dict[str, Any]:
    """Retrieve live active models from configured providers without hardcoding unavailable models."""
    settings = get_settings()
    models: list[dict[str, Any]] = []
    error_msg: Optional[str] = None
    configured = _groq_provider.is_configured() or _custom_provider.is_configured()

    if _groq_provider.is_configured():
        try:
            models.extend(await _groq_provider.fetch_models(force_refresh=force_refresh))
        except LLMConfigurationError as exc:
            configured = False
            error_msg = str(exc)
        except Exception as exc:
            logger.warning("Groq live model discovery error: %s", exc)
            error_msg = str(exc)
    else:
        error_msg = (
            "GROQ_API_KEY is not configured. Add it to backend/.env to retrieve available Groq models."
        )

    if _custom_provider.is_configured():
        try:
            models.extend(await _custom_provider.fetch_models(force_refresh=force_refresh))
        except Exception as exc:
            logger.warning("Custom provider model discovery error: %s", exc)

    default_entry = next((m for m in models if m.get("is_default")), None)
    default_id = default_entry["id"] if default_entry else (models[0]["id"] if models else None)

    return {
        "models": models,
        "default_model": default_id,
        "source": "groq_api" if settings.llm_provider.lower() == "groq" else settings.llm_provider,
        "configured": configured,
        "error": error_msg,
    }


async def get_all_models(force_refresh: bool = False) -> list[dict[str, Any]]:
    """Return discovered active models list."""
    catalog = await fetch_models_catalog(force_refresh=force_refresh)
    return catalog["models"]


async def get_default_model_id() -> Optional[str]:
    """Return the active default model ID from live discovery (or configured fallback if unconfigured)."""
    catalog = await fetch_models_catalog()
    if catalog["default_model"]:
        return catalog["default_model"]
    return get_settings().groq_default_model


async def get_model_capabilities(model_id: Optional[str]) -> Optional[dict[str, Any]]:
    """Look up live capabilities for a model ID (supports_tools, supports_json_mode, etc.)."""
    models = await get_all_models()
    if not models:
        return None
    if model_id and model_id.strip():
        found = next((m for m in models if m["id"] == model_id.strip()), None)
        if found:
            return found
    return next((m for m in models if m.get("is_default")), models[0])


async def resolve_valid_model(model_id: Optional[str]) -> Optional[str]:
    """Return model_id if currently available from Groq; otherwise return the live default model."""
    models = await get_all_models()
    if not models:
        return model_id or get_settings().groq_default_model
    available_ids = {m["id"] for m in models}
    if model_id and model_id.strip() in available_ids:
        return model_id.strip()
    default_entry = next((m for m in models if m.get("is_default")), models[0])
    return default_entry["id"]


async def validate_requested_model(model_id: Optional[str]) -> Optional[str]:
    """Validate an explicit model choice against live models returned by the provider."""
    if model_id is None:
        return None
    candidate = model_id.strip()
    if not candidate:
        return None

    catalog = await fetch_models_catalog()
    if not catalog["configured"] or not catalog["models"]:
        if catalog["error"]:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=catalog["error"],
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No active models are currently available from Groq.",
        )

    available_ids = [m["id"] for m in catalog["models"]]
    if candidate not in available_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Model '{candidate}' is not available on your Groq account. Available models: {', '.join(available_ids)}.",
        )
    return candidate
