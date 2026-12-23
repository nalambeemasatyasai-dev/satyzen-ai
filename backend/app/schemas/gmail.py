"""Pydantic schemas for AI-powered Gmail Compose Popup and verified Gmail sending."""
import base64
import re
import uuid
from typing import Optional

from pydantic import BaseModel, Field, field_validator

EMAIL_ADDRESS_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
MAX_TOTAL_ATTACHMENT_BYTES = 5 * 1024 * 1024  # 5 MB decoded limit


def parse_and_validate_email_list(raw: Optional[str], required: bool = False) -> list[str]:
    """Parse comma-separated emails (or 'Name <email@domain>') and validate format."""
    if not raw or not raw.strip():
        if required:
            raise ValueError("At least one valid recipient email address is required.")
        return []

    addresses: list[str] = []
    for part in raw.split(","):
        candidate = part.strip()
        if not candidate:
            continue
        # Extract inside <...> if formatted as 'Display Name <addr@example.com>'
        match = re.search(r"<([^<>]+)>", candidate)
        addr_only = match.group(1).strip() if match else candidate
        if not EMAIL_ADDRESS_RE.match(addr_only):
            raise ValueError(f"Invalid email address: '{candidate}'")
        addresses.append(candidate)

    if required and not addresses:
        raise ValueError("At least one valid recipient email address is required.")
    return addresses


class EmailDraftPayload(BaseModel):
    to: str = ""
    cc: str = ""
    bcc: str = ""
    subject: str = ""
    body: str = ""
    tone: str = "professional"
    purpose: str = ""
    thread_id: Optional[str] = None
    in_reply_to: Optional[str] = None
    needs_recipient: bool = False
    missing_info_hint: Optional[str] = None


class EmailComposeRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=4000)
    conversation_id: Optional[uuid.UUID] = None
    existing_draft: Optional[EmailDraftPayload] = None
    model: Optional[str] = None


class EmailRegenerateRequest(BaseModel):
    existing_draft: EmailDraftPayload
    modification_instruction: Optional[str] = Field(default=None, max_length=1000)
    tone: Optional[str] = Field(default=None, max_length=40)
    model: Optional[str] = None


class EmailAttachmentInput(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", max_length=120)
    content_base64: str = Field(min_length=1)

    @field_validator("content_base64")
    @classmethod
    def validate_base64(cls, value: str) -> str:
        try:
            raw = base64.b64decode(value, validate=True)
        except Exception as exc:
            raise ValueError("Attachment content must be valid base64.") from exc
        if len(raw) > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError("Single attachment exceeds 5 MB limit.")
        return value


class EmailSendRequest(BaseModel):
    to: str = Field(min_length=3, max_length=1000)
    cc: Optional[str] = Field(default="", max_length=1000)
    bcc: Optional[str] = Field(default="", max_length=1000)
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=50000)
    thread_id: Optional[str] = Field(default=None, max_length=200)
    in_reply_to: Optional[str] = Field(default=None, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=160)
    attachments: list[EmailAttachmentInput] = Field(default_factory=list, max_length=5)

    @field_validator("to")
    @classmethod
    def validate_to(cls, value: str) -> str:
        parse_and_validate_email_list(value, required=True)
        return value.strip()

    @field_validator("cc", "bcc")
    @classmethod
    def validate_optional_recipients(cls, value: Optional[str]) -> str:
        parse_and_validate_email_list(value, required=False)
        return (value or "").strip()

    @field_validator("attachments")
    @classmethod
    def validate_total_attachment_size(
        cls, items: list[EmailAttachmentInput]
    ) -> list[EmailAttachmentInput]:
        total = sum(len(base64.b64decode(a.content_base64)) for a in items)
        if total > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError("Total attachments size cannot exceed 5 MB.")
        return items


class EmailSendResponse(BaseModel):
    status: str
    message_id: str
    thread_id: Optional[str] = None
    to: str
    subject: str
