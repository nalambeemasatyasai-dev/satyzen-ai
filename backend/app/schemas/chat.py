"""Conversational AI schemas."""
import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="New Conversation", min_length=1, max_length=200)
    model_name: Optional[str] = None


class ConversationUpdateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    model_used: Optional[str] = None
    tool_calls_json: Optional[list[dict[str, Any]]] = None
    workflow_draft_json: Optional[dict[str, Any]] = None
    email_draft_json: Optional[dict[str, Any]] = None
    calendar_event_draft_json: Optional[dict[str, Any]] = None
    created_at: datetime


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    model_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse] = []


class ChatSendRequest(BaseModel):
    message: str = Field(min_length=1, max_length=16000)
    model: Optional[str] = None
    enable_tools: bool = True
    attachment_text: Optional[str] = Field(default=None, max_length=20000)
    attachment_name: Optional[str] = Field(default=None, max_length=255)
    active_email_draft: Optional[dict[str, Any]] = None
    active_calendar_draft: Optional[dict[str, Any]] = None


class ModelInfoResponse(BaseModel):
    id: str
    label: str
    provider: str
    owned_by: Optional[str] = None
    context_window: Optional[int] = None
    supports_tools: bool = False
    supports_json_mode: bool = False
    supports_streaming: bool = True
    is_default: bool = False
    configured: bool = True


class ModelsCatalogResponse(BaseModel):
    models: list[ModelInfoResponse] = []
    default_model: Optional[str] = None
    source: str = "groq_api"
    configured: bool = True
    error: Optional[str] = None
