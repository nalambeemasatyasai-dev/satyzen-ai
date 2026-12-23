"""Authentication routes: register, login, current user profile, preferences."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    UserLoginRequest,
    UserPreferencesUpdate,
    UserRegisterRequest,
    UserResponse,
)
from app.services.llm.registry import get_default_model_id, resolve_valid_model, validate_requested_model

router = APIRouter(prefix="/auth", tags=["Authentication"])


async def _to_user_response(user: User) -> UserResponse:
    resolved_model = await resolve_valid_model(user.preferred_model) or user.preferred_model
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        preferred_model=resolved_model,
        theme=user.theme,
        timezone=user.timezone,
        created_at=user.created_at,
    )


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: UserRegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AuthTokenResponse:
    normalized_email = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == normalized_email))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    default_model = await get_default_model_id() or "openai/gpt-oss-120b"
    user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
        preferred_model=default_model,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(str(user.id))
    return AuthTokenResponse(access_token=token, user=await _to_user_response(user))


@router.post("/login", response_model=AuthTokenResponse)
async def login(
    payload: UserLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AuthTokenResponse:
    normalized_email = payload.email.strip().lower()
    q = await db.execute(select(User).where(User.email == normalized_email))
    user = q.scalar_one_or_none()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled.")

    token = create_access_token(str(user.id))
    return AuthTokenResponse(access_token=token, user=await _to_user_response(user))


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: Annotated[User, Depends(get_current_user)]) -> UserResponse:
    return await _to_user_response(current_user)


@router.patch("/me", response_model=UserResponse)
async def update_preferences(
    payload: UserPreferencesUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    if payload.full_name is not None:
        current_user.full_name = payload.full_name.strip()
    if payload.preferred_model is not None:
        validated = await validate_requested_model(payload.preferred_model)
        if validated is not None:
            current_user.preferred_model = validated
    if payload.theme is not None:
        current_user.theme = payload.theme
    if payload.timezone is not None:
        current_user.timezone = payload.timezone.strip()

    await db.commit()
    await db.refresh(current_user)
    return await _to_user_response(current_user)
