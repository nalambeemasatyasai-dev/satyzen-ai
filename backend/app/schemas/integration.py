"""Integration status and Google OAuth schemas."""
import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class IntegrationStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[uuid.UUID] = None
    provider: str
    display_name: str
    account_email: Optional[str] = None
    status: str
    configured_on_server: bool
    scopes: list[str] = []
    last_synced_at: Optional[datetime] = None
    setup_hint: Optional[str] = None


class GoogleOAuthStartResponse(BaseModel):
    authorization_url: str
    state: str


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: Optional[str] = Field(default=None, max_length=500)
