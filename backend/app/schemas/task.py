"""Task management schemas."""
import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=4000)
    priority: str = Field(default="medium", pattern="^(low|medium|high|urgent)$")
    due_at: Optional[datetime] = None
    workflow_id: Optional[uuid.UUID] = None


class TaskUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[str] = Field(default=None, pattern="^(pending|todo|in_progress|completed|cancelled)$")
    priority: Optional[str] = Field(default=None, pattern="^(low|medium|high|urgent)$")
    due_at: Optional[datetime] = None

    @field_validator("status")
    @classmethod
    def normalize_status(cls, value: Optional[str]) -> Optional[str]:
        if value == "todo":
            return "pending"
        return value


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: Optional[uuid.UUID] = None
    title: str
    description: str
    status: str
    priority: str
    due_at: Optional[datetime] = None
    is_overdue: bool = False
    completed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
