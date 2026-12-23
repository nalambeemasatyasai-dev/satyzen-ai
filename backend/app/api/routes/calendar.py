"""Google Calendar AI drafting, regeneration, calendar listing, and idempotent event creation routes."""
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.conversation import Conversation, Message
from app.models.execution import ApprovalRequest
from app.models.user import User
from app.schemas.calendar import (
    CalendarDraftGenerateRequest,
    CalendarDraftRegenerateRequest,
    CalendarEventCreateRequest,
    CalendarEventCreateResponse,
    CalendarEventDraftPayload,
    CalendarInfo,
    CalendarListResponse,
)
from app.services.event_composer import (
    generate_calendar_event_draft,
    resolve_user_timezone,
)
from app.services.integrations.calendar_service import list_user_calendars
from app.services.integrations.google_oauth import IntegrationNotConfiguredError
from app.services.llm.base import LLMConfigurationError
from app.services.llm.registry import resolve_valid_model
from app.services.mcp_layer.manager import ToolValidationError, mcp_manager
from app.services.notification_service import dispatch_notification

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/calendar", tags=["Google Calendar Event Composer"])


@router.get("/calendars", response_model=CalendarListResponse)
async def get_calendars(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CalendarListResponse:
    """List connected Google Calendars for selection inside the Event Creation Popup."""
    fallback_tz = resolve_user_timezone(current_user.timezone)
    try:
        items = await list_user_calendars(db, current_user.id)
        if not items:
            items = [
                {
                    "id": "primary",
                    "summary": "Primary Calendar",
                    "primary": True,
                    "time_zone": fallback_tz,
                }
            ]
        return CalendarListResponse(
            connected=True,
            calendars=[CalendarInfo(**item) for item in items],
        )
    except IntegrationNotConfiguredError:
        return CalendarListResponse(
            connected=False,
            calendars=[
                CalendarInfo(
                    id="primary",
                    summary="Primary Calendar (Connect Google to sync calendars)",
                    primary=True,
                    time_zone=fallback_tz,
                )
            ],
        )
    except Exception as exc:
        logger.warning("Failed to list calendars for user %s: %s", current_user.id, type(exc).__name__)
        return CalendarListResponse(
            connected=False,
            calendars=[
                CalendarInfo(
                    id="primary",
                    summary="Primary Calendar",
                    primary=True,
                    time_zone=fallback_tz,
                )
            ],
        )


@router.post("/draft/generate", response_model=CalendarEventDraftPayload)
async def generate_calendar_draft(
    payload: CalendarDraftGenerateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CalendarEventDraftPayload:
    """Generate a structured Google Calendar event draft from natural language and conversation context."""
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
    eff_tz = resolve_user_timezone(payload.timezone or current_user.timezone)
    try:
        return await generate_calendar_event_draft(
            instruction=payload.instruction,
            user_name=current_user.full_name,
            user_timezone=eff_tz,
            conversation_history=history,
            existing_draft=payload.existing_draft,
            model=chosen_model,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Could not generate calendar event draft: {exc}",
        ) from exc


@router.post("/draft/regenerate", response_model=CalendarEventDraftPayload)
async def regenerate_calendar_draft(
    payload: CalendarDraftRegenerateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
) -> CalendarEventDraftPayload:
    """Regenerate or refine an open calendar event draft while preserving untouched fields."""
    chosen_model = await resolve_valid_model(payload.model or current_user.preferred_model)
    instruction = (
        payload.modification_instruction.strip()
        if payload.modification_instruction and payload.modification_instruction.strip()
        else (
            f"Regenerate polished title and description for this calendar event "
            f"while preserving its date, time, timezone, and attendees. Purpose: "
            f"{payload.existing_draft.purpose or payload.existing_draft.title}"
        )
    )
    eff_tz = resolve_user_timezone(payload.existing_draft.timezone or current_user.timezone)
    try:
        return await generate_calendar_event_draft(
            instruction=instruction,
            user_name=current_user.full_name,
            user_timezone=eff_tz,
            existing_draft=payload.existing_draft,
            model=chosen_model,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Could not regenerate calendar event draft: {exc}",
        ) from exc


@router.post("/events", response_model=CalendarEventCreateResponse)
async def create_calendar_event(
    payload: CalendarEventCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CalendarEventCreateResponse:
    """Validate and create a confirmed Google Calendar event via MCP with idempotent duplicate protection."""
    scoped_idem_key = f"gcal_event:{current_user.id}:{payload.idempotency_key.strip()}"

    existing_q = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.idempotency_key == scoped_idem_key)
    )
    existing = existing_q.scalar_one_or_none()
    if existing:
        if existing.status == "executed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This calendar event has already been created (duplicate creation prevented).",
            )
        if existing.status == "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Calendar event creation is already in progress.",
            )
        # Allow clean retry after an earlier failure
        existing.status = "pending"
        existing.reviewed_at = datetime.now(timezone.utc)
        existing.execution_result = None
        audit_row = existing
    else:
        audit_row = ApprovalRequest(
            user_id=current_user.id,
            action_type="calendar_create_event",
            title=f"Create calendar event: {payload.title[:120]}",
            description=(
                f"User confirmed creating Google Calendar event '{payload.title}' "
                f"on {payload.start_date} ({payload.timezone})."
            ),
            payload_json={
                "title": payload.title,
                "start_date": payload.start_date,
                "start_time": payload.start_time,
                "end_date": payload.end_date,
                "end_time": payload.end_time,
                "all_day": payload.all_day,
                "timezone": payload.timezone,
                "calendar_id": payload.calendar_id,
                "attendees_count": len(payload.attendees),
            },
            idempotency_key=scoped_idem_key,
            status="pending",
            reviewed_at=datetime.now(timezone.utc),
        )
        db.add(audit_row)

    await db.commit()
    await db.refresh(audit_row)

    # Convert date/time + IANA timezone into exact timezone-aware timestamps
    tz = ZoneInfo(payload.timezone)
    s_date = date.fromisoformat(payload.start_date)
    e_date = date.fromisoformat(payload.end_date or payload.start_date)

    if payload.all_day:
        start_dt = datetime.combine(s_date, time(0, 0), tzinfo=tz)
        end_dt_excl = e_date + timedelta(days=1)
        start_iso = start_dt.isoformat()
        end_iso = datetime.combine(end_dt_excl, time(0, 0), tzinfo=tz).isoformat()
        end_date_exclusive = end_dt_excl.isoformat()
    else:
        s_h, s_m = map(int, (payload.start_time or "09:00").split(":"))
        e_h, e_m = map(int, (payload.end_time or "10:00").split(":"))
        start_iso = datetime.combine(s_date, time(s_h, s_m), tzinfo=tz).isoformat()
        end_iso = datetime.combine(e_date, time(e_h, e_m), tzinfo=tz).isoformat()
        end_date_exclusive = None

    mcp_args: dict[str, Any] = {
        "summary": payload.title.strip(),
        "start_iso": start_iso,
        "end_iso": end_iso,
        "description": payload.description or "",
        "location": payload.location or "",
        "timezone_name": payload.timezone,
        "calendar_id": payload.calendar_id or "primary",
        "all_day": payload.all_day,
        "start_date": payload.start_date if payload.all_day else None,
        "end_date_exclusive": end_date_exclusive,
        "attendees": list(payload.attendees) if payload.attendees else None,
        "reminders": [r.model_dump() for r in payload.reminders] if payload.reminders else None,
        "recurrence": [payload.recurrence_rule] if payload.recurrence_rule else None,
    }

    try:
        created = await mcp_manager.invoke_tool(
            db=db,
            user_id=current_user.id,
            tool_name="calendar_create_event",
            arguments=mcp_args,
            confirmed=True,
        )
    except ToolValidationError as exc:
        audit_row.status = "failed"
        audit_row.execution_result = str(exc)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    except Exception as exc:
        err_str = str(exc)
        audit_row.status = "failed"
        audit_row.execution_result = err_str
        await db.commit()
        lower_err = err_str.lower()
        if (
            "not connected" in lower_err
            or "not configured" in lower_err
            or "reconnect your google" in lower_err
            or "connect google" in lower_err
        ):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_str) from exc
        logger.warning("Google Calendar event creation failed for user %s: %s", current_user.id, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Google Calendar creation failed: {err_str}",
        ) from exc

    if not created.get("event_id"):
        audit_row.status = "failed"
        audit_row.execution_result = "Google Calendar API did not return a confirmed event ID."
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google Calendar API did not return a confirmed event ID.",
        )

    audit_row.status = "executed"
    audit_row.execution_result = f"Created Google Calendar event (event_id={created['event_id']})"
    await dispatch_notification(
        db=db,
        user=current_user,
        title=f"Event Created: {payload.title[:120]}",
        message=(
            f"Scheduled '{payload.title}' on {payload.start_date} "
            f"({payload.timezone}) in Google Calendar (ID: {created['event_id']})."
        ),
        level="success",
    )
    await db.commit()

    return CalendarEventCreateResponse(
        status="created",
        event_id=created["event_id"],
        html_link=created.get("html_link"),
        summary=created.get("summary") or payload.title,
        calendar_id=created.get("calendar_id") or payload.calendar_id,
        start=created.get("start") or {},
        end=created.get("end") or {},
        attendees_count=int(created.get("attendees_count") or len(payload.attendees)),
    )
