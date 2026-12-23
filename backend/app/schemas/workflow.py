"""Workflow planning, editing, scheduling, and execution schemas."""
import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class WorkflowStepSchema(BaseModel):
    step_order: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=150)
    tool_name: str = Field(min_length=1, max_length=120)
    parameters_json: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False
    description: str = ""


class WorkflowStepResponse(WorkflowStepSchema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class WorkflowScheduleSchema(BaseModel):
    cron_expression: str = Field(min_length=5, max_length=100)
    human_readable: str = Field(min_length=1, max_length=200)
    timezone: str = "UTC"
    enabled: bool = False


class WorkflowScheduleResponse(WorkflowScheduleSchema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    next_run_at: Optional[datetime] = None
    last_run_at: Optional[datetime] = None


class WorkflowPlanRequest(BaseModel):
    instruction: str = Field(min_length=3, max_length=4000)
    conversation_id: Optional[uuid.UUID] = None
    timezone: Optional[str] = None


class WorkflowDraftPayload(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=2, max_length=2000)
    original_instruction: str = Field(min_length=2, max_length=4000)
    trigger_type: str = Field(pattern="^(manual|scheduled)$")
    required_integrations: list[str] = Field(default_factory=list)
    steps: list[WorkflowStepSchema] = Field(min_length=1)
    schedule: Optional[WorkflowScheduleSchema] = None
    activate_immediately: bool = False
    conversation_id: Optional[uuid.UUID] = None


class WorkflowUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    description: Optional[str] = Field(default=None, min_length=2, max_length=2000)
    status: Optional[str] = Field(default=None, pattern="^(draft|active|paused|archived)$")
    trigger_type: Optional[str] = Field(default=None, pattern="^(manual|scheduled)$")
    steps: Optional[list[WorkflowStepSchema]] = None
    schedule: Optional[WorkflowScheduleSchema] = None


class WorkflowResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: Optional[uuid.UUID] = None
    name: str
    description: str
    original_instruction: str
    trigger_type: str
    status: str
    required_integrations: list[str]
    requires_approval_on_actions: bool
    last_run_at: Optional[datetime] = None
    last_status: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    steps: list[WorkflowStepResponse] = []
    schedule: Optional[WorkflowScheduleResponse] = None


class ExecutionRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_name: Optional[str] = None
    idempotency_key: str
    trigger_source: str
    status: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    step_results_json: list[dict[str, Any]] = []
    summary_output: Optional[str] = None
    error_message: Optional[str] = None
    retry_count: int = 0
