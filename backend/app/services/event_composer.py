"""AI-powered natural-language Google Calendar event extraction, drafting, and refinement."""
import json
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app.schemas.calendar import (
    CalendarEventDraftPayload,
    CalendarReminder,
    HH_MM_RE,
    ISO_DATE_RE,
    validate_attendee_list,
)
from app.services.email_composer import extract_emails_from_text
from app.services.llm.registry import (
    get_all_models,
    get_llm_provider,
    get_model_capabilities,
)

DEFAULT_CALENDAR_TIMEZONE = "Asia/Kolkata"

EXPLICIT_DURATION_RE = re.compile(
    r"\b(from\s+\d{1,2}(:\d{2})?\s*(am|pm)?\s+(to|-|until)\s+\d{1,2}|"
    r"for\s+(\d+|one|two|three|four|half)\s*(an\s+)?(hour|hours|hr|hrs|minute|minutes|min|mins)|"
    r"\d+\s*(hr|hrs|hour|hours|minute|minutes|min|mins)\s+long|all[- ]day)\b",
    re.IGNORECASE,
)


def resolve_user_timezone(tz_name: Optional[str]) -> str:
    """Resolve valid user timezone, defaulting to Satyzen's configured Asia/Kolkata."""
    candidate = (tz_name or "").strip()
    if candidate:
        try:
            ZoneInfo(candidate)
            return candidate
        except Exception:
            pass
    return DEFAULT_CALENDAR_TIMEZONE


def build_relative_date_anchor(now_local: datetime) -> str:
    """Produce an exact multi-day calendar reference table so the LLM never guesses weekdays or years."""
    lines = [
        f"Current local date & time: {now_local.strftime('%Y-%m-%d %H:%M')} ({now_local.strftime('%A')})",
        f"Tomorrow: {(now_local.date() + timedelta(days=1)).isoformat()} ({(now_local.date() + timedelta(days=1)).strftime('%A')})",
        "Upcoming 14 days lookup:",
    ]
    for offset in range(0, 14):
        d = now_local.date() + timedelta(days=offset)
        tag = "Today" if offset == 0 else ("Tomorrow" if offset == 1 else d.strftime("%A"))
        lines.append(f"  - {d.isoformat()} -> {d.strftime('%A')} ({tag})")
    lines.append(
        "Interpretation note for weekdays (e.g. 'next Monday', 'next Friday'): resolve strictly against the lookup dates above; "
        "for month+day without year (e.g. 'December 21'), use the upcoming occurrence on or after Today."
    )
    return "\n".join(lines)


def _filter_valid_attendees(raw_attendees: Any) -> tuple[list[str], list[str]]:
    """Separate valid email addresses from plain names so invalid strings never reach Calendar API."""
    if not isinstance(raw_attendees, list):
        return [], []
    valid: list[str] = []
    non_email_names: list[str] = []
    for item in raw_attendees:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            checked = validate_attendee_list([text])
            for addr in checked:
                if addr not in valid:
                    valid.append(addr)
        except ValueError:
            if text not in non_email_names:
                non_email_names.append(text)
    return valid, non_email_names


def _normalize_hhmm(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if HH_MM_RE.match(s):
        return s
    # Accept H:MM -> pad leading zero
    m = re.match(r"^(\d):([0-5]\d)$", s)
    if m:
        return f"0{m.group(1)}:{m.group(2)}"
    return None


def _parse_reminders(raw_reminders: Any, existing: Optional[CalendarEventDraftPayload]) -> list[CalendarReminder]:
    if isinstance(raw_reminders, list) and raw_reminders:
        parsed: list[CalendarReminder] = []
        for item in raw_reminders[:5]:
            if isinstance(item, dict):
                method = "email" if str(item.get("method", "popup")).lower() == "email" else "popup"
                try:
                    mins = max(0, min(int(item.get("minutes", 30)), 40320))
                except (TypeError, ValueError):
                    mins = 30
                parsed.append(CalendarReminder(method=method, minutes=mins))
        if parsed:
            return parsed
    if existing and existing.reminders:
        return list(existing.reminders)
    return [CalendarReminder(method="popup", minutes=30)]


async def generate_calendar_event_draft(
    instruction: str,
    user_name: str,
    user_timezone: Optional[str] = None,
    conversation_history: Optional[list[dict[str, str]]] = None,
    existing_draft: Optional[CalendarEventDraftPayload] = None,
    model: Optional[str] = None,
    reference_now: Optional[datetime] = None,
) -> CalendarEventDraftPayload:
    """Use the configured LLM provider + timezone-aware date grounding to extract or modify an event draft."""
    provider = get_llm_provider()
    tz_name = resolve_user_timezone(existing_draft.timezone if existing_draft else user_timezone)
    tz = ZoneInfo(tz_name)
    now_local = reference_now.astimezone(tz) if reference_now else datetime.now(tz)

    chosen_model = model
    caps = await get_model_capabilities(chosen_model)
    if caps and not caps.get("supports_json_mode", True):
        all_models = await get_all_models()
        json_capable = next((m for m in all_models if m.get("supports_json_mode")), None)
        if json_capable:
            chosen_model = json_capable["id"]
    use_json_mode = bool(caps.get("supports_json_mode", True)) if caps else True

    history_snippet = ""
    if conversation_history:
        recent = conversation_history[-10:]
        history_snippet = "\n".join(
            f"{m['role'].upper()}: {m['content'][:1000]}" for m in recent if m.get("content")
        )

    existing_section = ""
    if existing_draft:
        existing_section = (
            "\nExisting Calendar Event Draft to UPDATE (preserve untouched fields such as date, time, "
            "duration, timezone, location, description, attendees, reminders, calendar_id, and recurrence_rule "
            "unless the user asks to modify them):\n"
            f"- Title: {existing_draft.title}\n"
            f"- Start Date: {existing_draft.start_date}\n"
            f"- Start Time: {existing_draft.start_time or 'All day'}\n"
            f"- End Date: {existing_draft.end_date}\n"
            f"- End Time: {existing_draft.end_time or 'All day'}\n"
            f"- Duration Minutes: {existing_draft.duration_minutes}\n"
            f"- All Day: {existing_draft.all_day}\n"
            f"- Timezone: {existing_draft.timezone}\n"
            f"- Location: {existing_draft.location}\n"
            f"- Description: {existing_draft.description}\n"
            f"- Attendees: {', '.join(existing_draft.attendees)}\n"
            f"- Calendar ID: {existing_draft.calendar_id}\n"
            f"- Recurrence Rule: {existing_draft.recurrence_rule or 'None'}\n"
            f"- Purpose: {existing_draft.purpose}\n"
        )

    date_anchor = build_relative_date_anchor(now_local)
    explicit_emails = extract_emails_from_text(instruction)

    system_prompt = (
        "You are Satyzen AI's Smart Google Calendar Event Extractor & Composer.\n"
        "Understand natural-language calendar requests and convert them into structured, ready-to-edit event details.\n\n"
        f"User Name: {user_name}\n"
        f"Configured Timezone: {tz_name}\n"
        f"{date_anchor}\n\n"
        "Output strictly valid JSON with keys:\n"
        "{\n"
        '  "needs_clarification": false,\n'
        '  "clarification_question": null,\n'
        '  "title": "Concise clear event title (e.g. Exam, Meeting with Vijay, Evening Study Block)",\n'
        '  "start_date": "YYYY-MM-DD or empty string ONLY if needs_clarification=true",\n'
        '  "start_time": "24h HH:MM or null if all_day=true",\n'
        '  "end_date": "YYYY-MM-DD",\n'
        '  "end_time": "24h HH:MM or null if all_day=true",\n'
        '  "duration_minutes": 60,\n'
        '  "all_day": false,\n'
        '  "timezone": "' + tz_name + '",\n'
        '  "location": "Explicitly specified location or empty string (NEVER invent a location)",\n'
        '  "description": "Helpful, concise event description/notes matching the user intent (do not fabricate facts)",\n'
        '  "attendees": ["valid_email@example.com"],\n'
        '  "unverified_attendee_names": ["Vijay if only a first name without email was mentioned"],\n'
        '  "recurrence_rule": "RRULE:FREQ=DAILY or null (use e.g. RRULE:FREQ=DAILY for every day/evening, RRULE:FREQ=WEEKLY for weekly)",\n'
        '  "reminders": [{"method": "popup", "minutes": 30}],\n'
        '  "purpose": "Short summary of user intent",\n'
        '  "missing_info_hint": "Short optional hint for the UI if helpful (e.g. default duration or attendee email needed), else null"\n'
        "}\n\n"
        "Strict Rules:\n"
        "1. NEVER invent dates, locations, or email addresses. If a day number like 'on 21' has NO month/year in either "
        "the current request or conversation history, set needs_clarification=true, ask ONE focused clarification_question, "
        "and leave start_date empty.\n"
        "2. If conversation history establishes context (e.g. earlier message discussed December 2026 exams, and user says 'on 21 at 6 PM'), "
        "resolve start_date from that context ('2026-12-21').\n"
        "3. If a start time is specified with NO end time or duration (e.g. 'at 6 PM'), use duration_minutes=60 (1 hour default) "
        "and compute end_time accordingly.\n"
        "4. For reminders on a known date with no clock time (e.g. 'Remind me about my project submission next Friday'), "
        "pick that date with sensible morning reminder timing (e.g. 09:00–10:00, popup reminder 30 or 60 min) or all_day=false.\n"
        "5. For recurring requests like 'Block my calendar for studying every evening', start on Today's date "
        "(or Tomorrow if evening already passed), pick sensible evening hours (e.g. 18:00–19:00), and set recurrence_rule='RRULE:FREQ=DAILY'.\n"
        "6. Only put real email addresses in 'attendees'. If only a person's name was mentioned (e.g. 'Vijay'), "
        "put the name in the event title ('Meeting with Vijay') and in 'unverified_attendee_names', NOT a fake email.\n"
        "7. When modifying an existing draft (e.g. 'Change it to 7 PM', 'Make it two hours long', 'Move it to December 23'), "
        "keep the existing draft's duration (unless duration was changed), date (unless date was changed), timezone, attendees, location, and title."
    )

    user_prompt = f"User Calendar Request: {instruction}"
    if explicit_emails:
        user_prompt += f"\nExplicit emails detected in request: {', '.join(explicit_emails)}"
    if history_snippet:
        user_prompt += f"\n\nRecent Conversation Context:\n{history_snippet}"
    if existing_section:
        user_prompt += f"\n{existing_section}"

    result = await provider.complete(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        model=chosen_model,
        temperature=0.2,
        json_mode=use_json_mode,
    )

    raw_text = (result.content or "").strip()
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        fenced = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not fenced:
            raise ValueError("AI did not return structured JSON for the calendar event draft.")
        parsed = json.loads(fenced.group(0))

    needs_clarification = bool(parsed.get("needs_clarification", False))
    clarification_q = parsed.get("clarification_question")
    if needs_clarification:
        return CalendarEventDraftPayload(
            title=str(parsed.get("title") or (existing_draft.title if existing_draft else "")).strip(),
            timezone=tz_name,
            purpose=str(parsed.get("purpose") or instruction).strip(),
            needs_clarification=True,
            clarification_question=str(
                clarification_q or "Could you clarify the month/date and time for this event?"
            ).strip(),
        )

    raw_start_date = str(parsed.get("start_date") or "").strip()
    if not raw_start_date and existing_draft and existing_draft.start_date:
        raw_start_date = existing_draft.start_date

    if not ISO_DATE_RE.match(raw_start_date):
        return CalendarEventDraftPayload(
            title=str(parsed.get("title") or "").strip(),
            timezone=tz_name,
            purpose=str(parsed.get("purpose") or instruction).strip(),
            needs_clarification=True,
            clarification_question=str(
                clarification_q or "Please specify the exact date (month and day) for this event."
            ).strip(),
        )

    try:
        s_date_obj = date.fromisoformat(raw_start_date)
    except ValueError:
        return CalendarEventDraftPayload(
            timezone=tz_name,
            purpose=instruction.strip(),
            needs_clarification=True,
            clarification_question="I couldn't verify that calendar date. Which exact date should I use?",
        )

    all_day = bool(parsed.get("all_day", existing_draft.all_day if existing_draft else False))
    final_tz = resolve_user_timezone(str(parsed.get("timezone") or tz_name))
    event_tz = ZoneInfo(final_tz)

    # Duration normalization (default 60 minutes when user omits duration/end time)
    try:
        parsed_duration = int(parsed.get("duration_minutes") or 0)
    except (TypeError, ValueError):
        parsed_duration = 0
    if parsed_duration < 5:
        parsed_duration = existing_draft.duration_minutes if existing_draft else 60
    parsed_duration = min(parsed_duration, 10080)

    raw_start_time = _normalize_hhmm(parsed.get("start_time"))
    raw_end_time = _normalize_hhmm(parsed.get("end_time"))
    raw_end_date = str(parsed.get("end_date") or "").strip()

    default_duration_applied = False
    if all_day:
        final_start_time = None
        final_end_time = None
        try:
            e_date_obj = date.fromisoformat(raw_end_date) if ISO_DATE_RE.match(raw_end_date) else s_date_obj
        except ValueError:
            e_date_obj = s_date_obj
        if e_date_obj < s_date_obj:
            e_date_obj = s_date_obj
        final_end_date = e_date_obj.isoformat()
        final_duration = max(60, ((e_date_obj - s_date_obj).days + 1) * 1440)
    else:
        final_start_time = raw_start_time or (
            existing_draft.start_time if existing_draft and existing_draft.start_time else "09:00"
        )
        s_h, s_m = map(int, final_start_time.split(":"))
        start_dt = datetime.combine(s_date_obj, time(s_h, s_m), tzinfo=event_tz)

        duration_changed = existing_draft is not None and parsed_duration != existing_draft.duration_minutes
        start_shifted_with_stale_end = (
            existing_draft is not None
            and final_start_time != existing_draft.start_time
            and raw_end_time == existing_draft.end_time
            and parsed_duration == existing_draft.duration_minutes
        )

        if (
            raw_end_time
            and not (duration_changed and raw_end_time == existing_draft.end_time)
            and not start_shifted_with_stale_end
        ):
            try:
                e_date_obj = (
                    date.fromisoformat(raw_end_date) if ISO_DATE_RE.match(raw_end_date) else s_date_obj
                )
            except ValueError:
                e_date_obj = s_date_obj
            e_h, e_m = map(int, raw_end_time.split(":"))
            end_dt = datetime.combine(e_date_obj, time(e_h, e_m), tzinfo=event_tz)
            if end_dt <= start_dt:
                end_dt = start_dt + timedelta(minutes=parsed_duration)
        else:
            end_dt = start_dt + timedelta(minutes=parsed_duration)
            if not EXPLICIT_DURATION_RE.search(instruction) and existing_draft is None:
                default_duration_applied = True

        # Detect default 1h application even if LLM populated end_time automatically without user duration
        computed_dur = max(5, int((end_dt - start_dt).total_seconds() // 60))
        if (
            computed_dur == 60
            and not EXPLICIT_DURATION_RE.search(instruction)
            and existing_draft is None
        ):
            default_duration_applied = True

        final_end_date = end_dt.date().isoformat()
        final_end_time = end_dt.strftime("%H:%M")
        final_duration = computed_dur

    # Merge explicit email attendees carefully without inventing any non-email addresses
    llm_attendees, unverified_names = _filter_valid_attendees(parsed.get("attendees") or [])
    raw_unverified = parsed.get("unverified_attendee_names") or []
    if isinstance(raw_unverified, list):
        for n in raw_unverified:
            n_clean = str(n or "").strip()
            if n_clean and n_clean not in unverified_names:
                unverified_names.append(n_clean)

    instr_lower = instruction.lower()
    is_removing = any(kw in instr_lower for kw in ("remove", "clear", "delete", "no repeat", "stop repeat"))

    final_attendees: list[str] = []
    # Preserve existing draft attendees when editing an existing draft unless user asked to remove/clear
    if existing_draft and not is_removing:
        for addr in existing_draft.attendees:
            if addr not in final_attendees:
                final_attendees.append(addr)
    for addr in llm_attendees + explicit_emails:
        if addr not in final_attendees:
            final_attendees.append(addr)

    final_title = str(parsed.get("title") or "").strip() or (
        existing_draft.title if existing_draft and existing_draft.title else "New Calendar Event"
    )
    final_location = str(parsed.get("location") or "").strip()
    if not final_location and existing_draft and existing_draft.location and not is_removing:
        final_location = existing_draft.location

    final_description = str(parsed.get("description") or "").strip()
    if not final_description and existing_draft and existing_draft.description and not is_removing:
        final_description = existing_draft.description

    recurrence_raw = parsed.get("recurrence_rule")
    final_recurrence: Optional[str] = None
    if recurrence_raw and str(recurrence_raw).strip():
        cand = str(recurrence_raw).strip().upper()
        if cand.startswith(("RRULE:", "EXDATE:", "RDATE:")):
            final_recurrence = cand
    elif existing_draft and existing_draft.recurrence_rule and not is_removing:
        final_recurrence = existing_draft.recurrence_rule

    final_purpose = (
        (existing_draft.purpose.strip() if existing_draft and existing_draft.purpose.strip() else "")
        or str(parsed.get("purpose") or "").strip()
        or instruction.strip()
    )

    hint_parts: list[str] = []
    if parsed.get("missing_info_hint"):
        hint_parts.append(str(parsed["missing_info_hint"]).strip())
    if unverified_names and not explicit_emails:
        names_joined = ", ".join(unverified_names)
        if names_joined.lower() not in " ".join(hint_parts).lower():
            hint_parts.append(
                f"Attendee email for {names_joined} wasn't provided — add it under Attendees to send a calendar invite."
            )
    if default_duration_applied and not any("hour" in h.lower() or "duration" in h.lower() for h in hint_parts):
        hint_parts.append("Default 1-hour duration applied — adjust start/end time if needed.")

    final_hint = " ".join(h for h in hint_parts if h).strip() or None

    return CalendarEventDraftPayload(
        title=final_title,
        start_date=s_date_obj.isoformat(),
        start_time=final_start_time,
        end_date=final_end_date,
        end_time=final_end_time,
        duration_minutes=final_duration,
        all_day=all_day,
        timezone=final_tz,
        location=final_location,
        description=final_description,
        attendees=final_attendees,
        calendar_id=existing_draft.calendar_id if existing_draft else "primary",
        reminders=_parse_reminders(parsed.get("reminders"), existing_draft),
        recurrence_rule=final_recurrence,
        purpose=final_purpose,
        needs_clarification=False,
        clarification_question=None,
        missing_info_hint=final_hint,
        default_duration_applied=default_duration_applied,
    )
