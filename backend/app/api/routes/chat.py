"""Conversational AI routes: models, conversations CRUD, SSE streaming, and regenerate."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.conversation import Conversation, Message
from app.models.user import User
from app.schemas.chat import (
    ChatSendRequest,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationResponse,
    ConversationUpdateRequest,
    MessageResponse,
    ModelInfoResponse,
)
from app.services.chat_service import stream_chat_response
from app.services.llm.registry import (
    get_all_models,
    get_default_model_id,
    resolve_valid_model,
    validate_requested_model,
)

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.get("/models", response_model=list[ModelInfoResponse])
async def list_supported_models(
    _: Annotated[User, Depends(get_current_user)],
) -> list[ModelInfoResponse]:
    return [ModelInfoResponse(**m) for m in await get_all_models()]


@router.get("/conversations", response_model=list[ConversationResponse])
async def list_conversations(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ConversationResponse]:
    q = (
        select(Conversation, func.count(Message.id).label("msg_count"))
        .outerjoin(Message, Message.conversation_id == Conversation.id)
        .where(Conversation.user_id == current_user.id)
        .group_by(Conversation.id)
        .order_by(Conversation.updated_at.desc())
    )
    rows = (await db.execute(q)).all()
    available = await get_all_models()
    supported_ids = {m["id"] for m in available}
    default_id = await get_default_model_id()

    return [
        ConversationResponse(
            id=conv.id,
            title=conv.title,
            model_name=(conv.model_name if (not supported_ids or conv.model_name in supported_ids) else default_id),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            message_count=count,
        )
        for conv, count in rows
    ]


@router.post("/conversations", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    payload: ConversationCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConversationResponse:
    validated_model = await validate_requested_model(payload.model_name)
    conv = Conversation(
        user_id=current_user.id,
        title=payload.title.strip(),
        model_name=validated_model or await resolve_valid_model(current_user.preferred_model),
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        model_name=conv.model_name,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=0,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConversationDetailResponse:
    q = await db.execute(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.user_id == current_user.id)
    )
    conv = q.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        model_name=await resolve_valid_model(conv.model_name),
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=len(conv.messages),
        messages=[MessageResponse.model_validate(m) for m in conv.messages],
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationResponse)
async def rename_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConversationResponse:
    q = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == current_user.id
        )
    )
    conv = q.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    conv.title = payload.title.strip()
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        model_name=conv.model_name,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=0,
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    q = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == current_user.id
        )
    )
    conv = q.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    await db.delete(conv)
    await db.commit()


@router.post("/conversations/{conversation_id}/stream")
async def stream_message(
    conversation_id: uuid.UUID,
    payload: ChatSendRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> StreamingResponse:
    q = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == current_user.id
        )
    )
    conv = q.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

    if payload.model:
        validated_model = await validate_requested_model(payload.model)
        if validated_model:
            conv.model_name = validated_model

    return StreamingResponse(
        stream_chat_response(db=db, user=current_user, conversation=conv, payload=payload, request=request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/conversations/{conversation_id}/regenerate")
async def regenerate_last_response(
    conversation_id: uuid.UUID,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    model: str | None = None,
) -> StreamingResponse:
    q = await db.execute(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.user_id == current_user.id)
    )
    conv = q.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

    ordered = sorted(conv.messages, key=lambda m: m.created_at)
    if ordered and ordered[-1].role == "assistant":
        await db.delete(ordered[-1])
        await db.commit()
        ordered.pop()

    last_user = next((m for m in reversed(ordered) if m.role == "user"), None)
    if not last_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No previous user message found to regenerate.",
        )

    validated_model = await validate_requested_model(model)
    payload = ChatSendRequest(
        message=last_user.content,
        model=validated_model or await resolve_valid_model(conv.model_name),
        enable_tools=True,
    )
    return StreamingResponse(
        stream_chat_response(
            db=db,
            user=current_user,
            conversation=conv,
            payload=payload,
            request=request,
            skip_user_persist=True,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )
