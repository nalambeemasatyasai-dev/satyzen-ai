"""Pydantic schemas for AI-powered Google Calendar Event Creation Popup and verified event creation."""
import re
import uuid
from datetime import date, datetime, time
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.gmail import EMAIL_ADDRESS_RE

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HH_MM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def validate_iana_timezone(tz_name: str) -> str:
    candidate = (tz_name or "").strip()
    if not candidate:
        raise ValueError("Time zone cannot be empty.")
    try:
        ZoneInfo(candidate)
    except Exception as exc:
        raise ValueError(f"Invalid IANA time zone: '{candidate}'") from exc
    return candidate


def validate_attendee_list(raw_list: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in raw_list:
        addr = (raw or "").strip()
        if not addr:
            continue
        match = re.search(r"<([^<>]+)>", addr)
        email_only = match.group(1).strip() if match else addr
        if not EMAIL_ADDRESS_RE.match(email_only):
            raise ValueError(f"Invalid attendee email address: '{addr}'")
        if addr not in cleaned:
            cleaned.append(addr)
    return cleaned


class CalendarReminder(BaseModel):
    method: Literal["popup", "email"] = "popup"
    minutes: int = Field(default=30, ge=0, le=40320)


class CalendarInfo(BaseModel):
    id: str
    summary: str
    primary: bool = False
    time_zone: Optional[str] = None
    access_role: Optional[str] = None
    background_color: Optional[str] = None


class CalendarListResponse(BaseModel):
    connected: bool
    calendars: list[CalendarInfo]


class CalendarEventDraftPayload(BaseModel):
    title: str = ""
    start_date: str = ""
    start_time: Optional[str] = "09:00"
    end_date: str = ""
    end_time: Optional[str] = "10:00"
    duration_minutes: int = Field(default=60, ge=5, le=10080)
    all_day: bool = False
    timezone: str = "Asia/Kolkata"
    location: str = ""
    description: str = ""
    attendees: list[str] = Field(default_factory=list)
    calendar_id: str = "primary"
    reminders: list[CalendarReminder] = Field(
        default_factory=lambda: [CalendarReminder(method="popup", minutes=30)]
    )
    recurrence_rule: Optional[str] = None
    purpose: str = ""
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    missing_info_hint: Optional[str] = None
    default_duration_applied: bool = False


class CalendarDraftGenerateRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=4000)
    conversation_id: Optional[uuid.UUID] = None
    existing_draft: Optional[CalendarEventDraftPayload] = None
    timezone: Optional[str] = Field(default=None, max_length=64)
    model: Optional[str] = None


class CalendarDraftRegenerateRequest(BaseModel):
    existing_draft: CalendarEventDraftPayload
    modification_instruction: Optional[str] = Field(default=None, max_length=1000)
    model: Optional[str] = None


class CalendarEventCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    start_date: str = Field(min_length=10, max_length=10)
    start_time: Optional[str] = Field(default=None, max_length=5)
    end_date: Optional[str] = Field(default=None, max_length=10)
    end_time: Optional[str] = Field(default=None, max_length=5)
    all_day: bool = False
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    location: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=8000)
    attendees: list[str] = Field(default_factory=list, max_length=50)
    calendar_id: str = Field(default="primary", min_length=1, max_length=255)
    reminders: list[CalendarReminder] = Field(default_factory=list, max_length=5)
    recurrence_rule: Optional[str] = Field(default=None, max_length=255)
    idempotency_key: str = Field(min_length=8, max_length=160)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        return validate_iana_timezone(value)

    @field_validator("start_date")
    @classmethod
    def check_start_date(cls, value: str) -> str:
        cleaned = value.strip()
        if not ISO_DATE_RE.match(cleaned):
            raise ValueError("start_date must be in YYYY-MM-DD format.")
        date.fromisoformat(cleaned)
        return cleaned

    @field_validator("end_date")
    @classmethod
    def check_end_date(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not ISO_DATE_RE.match(cleaned):
            raise ValueError("end_date must be in YYYY-MM-DD format.")
        date.fromisoformat(cleaned)
        return cleaned

    @field_validator("start_time", "end_time")
    @classmethod
    def check_time_str(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not HH_MM_RE.match(cleaned):
            raise ValueError("Time values must be in 24-hour HH:MM format.")
        return cleaned

    @field_validator("attendees")
    @classmethod
    def check_attendees(cls, value: list[str]) -> list[str]:
        return validate_attendee_list(value)

    @field_validator("recurrence_rule")
    @classmethod
    def check_recurrence(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().upper()
        if not cleaned.startswith(("RRULE:", "EXDATE:", "RDATE:")):
            raise ValueError("recurrence_rule must start with 'RRULE:'.")
        return cleaned

    @model_validator(mode="after")
    def validate_temporal_bounds(self) -> "CalendarEventCreateRequest":
        eff_end_date = self.end_date or self.start_date
        self.end_date = eff_end_date

        s_date = date.fromisoformat(self.start_date)
        e_date = date.fromisoformat(eff_end_date)

        if self.all_day:
            if e_date < s_date:
                raise ValueError("End date cannot be earlier than start date.")
            return self

        if not self.start_time or not self.end_time:
            raise ValueError("Start time and end time are required for timed events.")

        s_h, s_m = map(int, self.start_time.split(":"))
        e_h, e_m = map(int, self.end_time.split(":"))
        tz = ZoneInfo(self.timezone)
        start_dt = datetime.combine(s_date, time(s_h, s_m), tzinfo=tz)
        end_dt = datetime.combine(e_date, time(e_h, e_m), tzinfo=tz)

        if end_dt <= start_dt:
            raise ValueError("End date/time must be strictly after start date/time.")
        return self


class CalendarEventCreateResponse(BaseModel):
    status: str
    event_id: str
    html_link: Optional[str] = None
    summary: str
    calendar_id: str
    start: dict[str, Any]
    end: dict[str, Any]
    attendees_count: int = 0
