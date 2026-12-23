"""Activity, approvals, notifications, and MCP inspector schemas."""
import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ApprovalRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: Optional[uuid.UUID] = None
    execution_id: Optional[uuid.UUID] = None
    action_type: str
    title: str
    description: str
    payload_json: dict[str, Any]
    status: str
    reviewed_at: Optional[datetime] = None
    execution_result: Optional[str] = None
    created_at: datetime


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: Optional[uuid.UUID] = None
    execution_id: Optional[uuid.UUID] = None
    channel: str
    title: str
    message: str
    level: str
    delivery_status: str
    delivery_error: Optional[str] = None
    is_read: bool
    created_at: datetime


class McpToolResponse(BaseModel):
    name: str
    server_name: str
    description: str
    input_schema: dict[str, Any]
    permission_scope: str
    requires_confirmation: bool


class McpToolInvokeRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False
