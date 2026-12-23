"""Real Google Calendar API service (view schedule, detect conflicts, create after approval)."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from googleapiclient.discovery import build
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.calendar import validate_attendee_list
from app.services.integrations.google_oauth import get_google_credentials


async def list_user_calendars(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> list[dict[str, Any]]:
    """List Google Calendars where the user has write access."""
    creds = await get_google_credentials(db, user_id)

    def _fetch_calendars() -> list[dict[str, Any]]:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        res = service.calendarList().list(minAccessRole="writer").execute()
        calendars = [
            {
                "id": item.get("id", "primary"),
                "summary": item.get("summaryOverride") or item.get("summary") or "Calendar",
                "primary": bool(item.get("primary", False)),
                "time_zone": item.get("timeZone"),
                "access_role": item.get("accessRole"),
                "background_color": item.get("backgroundColor"),
            }
            for item in (res.get("items") or [])
        ]
        calendars.sort(key=lambda c: (0 if c["primary"] else 1, c["summary"].lower()))
        return calendars

    return await asyncio.to_thread(_fetch_calendars)


async def get_upcoming_events(
    db: AsyncSession,
    user_id: uuid.UUID,
    days: int = 7,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    """List upcoming events from the user's primary Google Calendar."""
    creds = await get_google_credentials(db, user_id)
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=max(1, min(days, 30)))

    def _fetch() -> list[dict[str, Any]]:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        res = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=now.isoformat(),
                timeMax=end.isoformat(),
                maxResults=min(max(max_results, 1), 50),
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        return _normalize_events(res.get("items", []))

    return await asyncio.to_thread(_fetch)


async def get_daily_schedule(
    db: AsyncSession,
    user_id: uuid.UUID,
    target_date: Optional[str] = None,
    timezone_name: str = "UTC",
) -> list[dict[str, Any]]:
    """Get all calendar events for today (or YYYY-MM-DD) in the user's timezone."""
    creds = await get_google_credentials(db, user_id)
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = timezone.utc

    if target_date:
        day = datetime.fromisoformat(target_date).date()
    else:
        day = datetime.now(tz).date()

    start_dt = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=tz)
    end_dt = start_dt + timedelta(days=1)

    def _fetch_day() -> list[dict[str, Any]]:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        res = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=start_dt.isoformat(),
                timeMax=end_dt.isoformat(),
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        return _normalize_events(res.get("items", []))

    return await asyncio.to_thread(_fetch_day)


async def check_scheduling_conflicts(
    db: AsyncSession,
    user_id: uuid.UUID,
    start_iso: str,
    end_iso: str,
) -> dict[str, Any]:
    """Check whether any existing events overlap [start_iso, end_iso]."""
    creds = await get_google_credentials(db, user_id)

    def _check() -> dict[str, Any]:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        res = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=start_iso,
                timeMax=end_iso,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        conflicts = _normalize_events(res.get("items", []))
        return {
            "has_conflict": len(conflicts) > 0,
            "conflict_count": len(conflicts),
            "conflicting_events": conflicts,
        }

    return await asyncio.to_thread(_check)


async def create_approved_calendar_event(
    db: AsyncSession,
    user_id: uuid.UUID,
    summary: str,
    start_iso: str,
    end_iso: str,
    description: str = "",
    location: str = "",
    timezone_name: str = "UTC",
    calendar_id: str = "primary",
    all_day: bool = False,
    start_date: Optional[str] = None,
    end_date_exclusive: Optional[str] = None,
    attendees: Optional[list[str]] = None,
    reminders: Optional[list[dict[str, Any]]] = None,
    recurrence: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Create a Google Calendar event. MUST only be called after explicit user approval."""
    clean_attendees = validate_attendee_list(attendees or [])
    creds = await get_google_credentials(db, user_id)

    def _create() -> dict[str, Any]:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        if all_day and start_date and end_date_exclusive:
            start_obj: dict[str, Any] = {"date": start_date}
            end_obj: dict[str, Any] = {"date": end_date_exclusive}
        else:
            start_obj = {"dateTime": start_iso, "timeZone": timezone_name}
            end_obj = {"dateTime": end_iso, "timeZone": timezone_name}

        body: dict[str, Any] = {
            "summary": summary,
            "description": description,
            "start": start_obj,
            "end": end_obj,
        }
        if location:
            body["location"] = location
        if clean_attendees:
            body["attendees"] = [{"email": addr} for addr in clean_attendees]
        if reminders:
            body["reminders"] = {
                "useDefault": False,
                "overrides": [
                    {
                        "method": "email" if str(r.get("method", "popup")) == "email" else "popup",
                        "minutes": int(r.get("minutes", 30)),
                    }
                    for r in reminders[:5]
                ],
            }
        if recurrence:
            body["recurrence"] = [r for r in recurrence if r]

        created = (
            service.events()
            .insert(
                calendarId=calendar_id or "primary",
                body=body,
                sendUpdates="all" if clean_attendees else "none",
            )
            .execute()
        )
        if not created or not created.get("id"):
            raise RuntimeError("Google Calendar API did not return a confirmed event ID.")
        return {
            "event_id": created["id"],
            "html_link": created.get("htmlLink"),
            "summary": created.get("summary") or summary,
            "calendar_id": calendar_id or "primary",
            "start": created.get("start") or start_obj,
            "end": created.get("end") or end_obj,
            "attendees_count": len(created.get("attendees") or clean_attendees),
            "status": "created",
        }

    return await asyncio.to_thread(_create)


def _normalize_events(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for ev in items:
        start = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date")
        end = ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date")
        normalized.append(
            {
                "id": ev.get("id"),
                "summary": ev.get("summary", "(Untitled Event)"),
                "start": start,
                "end": end,
                "location": ev.get("location", ""),
                "status": ev.get("status", "confirmed"),
                "html_link": ev.get("htmlLink", ""),
                "attendees_count": len(ev.get("attendees") or []),
            }
        )
    return normalized
