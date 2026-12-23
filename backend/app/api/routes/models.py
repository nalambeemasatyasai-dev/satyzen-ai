"""Live AI model discovery endpoint backed by GroqCloud `/openai/v1/models`."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_user
from app.models.user import User
from app.schemas.chat import ModelsCatalogResponse
from app.services.llm.registry import fetch_models_catalog

router = APIRouter(prefix="/models", tags=["Models"])


@router.get("", response_model=ModelsCatalogResponse)
async def get_available_models(
    _: Annotated[User, Depends(get_current_user)],
    refresh: bool = Query(default=False, description="Bypass short cache and fetch live from Groq API"),
) -> ModelsCatalogResponse:
    """Return active, chat-capable AI models retrieved dynamically from the configured provider."""
    catalog = await fetch_models_catalog(force_refresh=refresh)
    return ModelsCatalogResponse(**catalog)
