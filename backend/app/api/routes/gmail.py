"""Gmail AI compose, regenerate, and verified duplicate-safe sending routes."""
import logging
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.conversation import Conversation, Message
from app.models.execution import ApprovalRequest
from app.models.user import User
from app.schemas.gmail import (
    EmailComposeRequest,
    EmailDraftPayload,
    EmailRegenerateRequest,
    EmailSendRequest,
    EmailSendResponse,
)
from app.services.email_composer import generate_email_draft
from app.services.integrations.gmail_service import send_approved_email
from app.services.integrations.google_oauth import IntegrationNotConfiguredError
from app.services.llm.base import LLMConfigurationError
from app.services.llm.registry import resolve_valid_model
from app.services.notification_service import dispatch_notification

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gmail", tags=["Gmail Compose"])


@router.post("/compose/generate", response_model=EmailDraftPayload)
async def generate_compose_draft(
    payload: EmailComposeRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> EmailDraftPayload:
    """Generate a complete AI email draft (To, Subject, Body) from a natural-language prompt."""
    history: list[dict[str, str]] = []
    if payload.conversation_id:
        conv_q = await db.execute(
            select(Conversation).where(
                Conversation.id == payload.conversation_id,
                Conversation.user_id == current_user.id,
            )
        )
        conv = conv_q.scalar_one_or_none()
        if conv:
            msg_q = await db.execute(
                select(Message)
                .where(Message.conversation_id == conv.id)
                .order_by(Message.created_at.asc())
            )
            history = [
                {"role": m.role, "content": m.content}
                for m in msg_q.scalars().all()[-12:]
                if m.role in ("user", "assistant")
            ]

    chosen_model = await resolve_valid_model(payload.model or current_user.preferred_model)
    try:
        return await generate_email_draft(
            instruction=payload.instruction,
            user_name=current_user.full_name,
            user_email=current_user.email,
            conversation_history=history,
            existing_draft=payload.existing_draft,
            model=chosen_model,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Could not generate email draft: {exc}",
        ) from exc


@router.post("/compose/regenerate", response_model=EmailDraftPayload)
async def regenerate_compose_draft(
    payload: EmailRegenerateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
) -> EmailDraftPayload:
    """Regenerate or refine an open compose draft while preserving recipient & original purpose."""
    chosen_model = await resolve_valid_model(payload.model or current_user.preferred_model)
    instruction = (
        payload.modification_instruction.strip()
        if payload.modification_instruction and payload.modification_instruction.strip()
        else f"Regenerate a fresh version of this email for purpose: {payload.existing_draft.purpose or payload.existing_draft.subject}"
    )
    try:
        return await generate_email_draft(
            instruction=instruction,
            user_name=current_user.full_name,
            user_email=current_user.email,
            existing_draft=payload.existing_draft,
            requested_tone=payload.tone,
            model=chosen_model,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Could not regenerate email draft: {exc}",
        ) from exc


@router.post("/send", response_model=EmailSendResponse)
async def send_composed_email(
    payload: EmailSendRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> EmailSendResponse:
    """Validate and send an email through Gmail API with idempotent duplicate-send protection."""
    scoped_idem_key = f"gmail_compose:{current_user.id}:{payload.idempotency_key.strip()}"

    existing_q = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.idempotency_key == scoped_idem_key)
    )
    existing = existing_q.scalar_one_or_none()
    if existing:
        if existing.status == "executed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email has already been sent (duplicate send prevented).",
            )
        if existing.status == "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email send is already in progress.",
            )
        # Allow clean retry if a previous attempt failed
        existing.status = "pending"
        existing.reviewed_at = datetime.now(timezone.utc)
        existing.execution_result = None
        audit_row = existing
    else:
        audit_row = ApprovalRequest(
            user_id=current_user.id,
            action_type="gmail_send_email",
            title=f"Send email: {payload.subject[:120]}",
            description=f"User confirmed sending email to {payload.to} from Compose Popup.",
            payload_json={
                "to": payload.to,
                "cc": payload.cc or "",
                "bcc": payload.bcc or "",
                "subject": payload.subject,
                "attachment_count": len(payload.attachments),
            },
            idempotency_key=scoped_idem_key,
            status="pending",
            reviewed_at=datetime.now(timezone.utc),
        )
        db.add(audit_row)

    await db.commit()
    await db.refresh(audit_row)

    attachments_dicts = [a.model_dump() for a in payload.attachments]
    try:
        sent_result = await send_approved_email(
            db=db,
            user_id=current_user.id,
            to=payload.to,
            cc=payload.cc,
            bcc=payload.bcc,
            subject=payload.subject,
            body=payload.body,
            thread_id=payload.thread_id,
            in_reply_to=payload.in_reply_to,
            attachments=attachments_dicts,
        )
    except IntegrationNotConfiguredError as exc:
        audit_row.status = "failed"
        audit_row.execution_result = str(exc)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        audit_row.status = "failed"
        audit_row.execution_result = str(exc)
        await db.commit()
        logger.warning("Gmail send failed for user %s: %s", current_user.id, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Gmail delivery failed: {exc}",
        ) from exc

    audit_row.status = "executed"
    audit_row.execution_result = f"Sent via Gmail (message_id={sent_result['message_id']})"
    await dispatch_notification(
        db=db,
        user=current_user,
        title=f"Email Sent: {payload.subject[:120]}",
        message=f"Sent to {payload.to} via Gmail (Message ID: {sent_result['message_id']}).",
        level="success",
    )
    await db.commit()

    return EmailSendResponse(
        status="sent",
        message_id=sent_result["message_id"],
        thread_id=sent_result.get("thread_id"),
        to=payload.to,
        subject=payload.subject,
    )
