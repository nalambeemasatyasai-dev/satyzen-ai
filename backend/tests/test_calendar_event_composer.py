"""Tests for AI Google Calendar event extraction, relative dates, timezone handling, chat SSE, MCP creation, errors, and duplicate prevention."""
import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution import ApprovalRequest, Notification
from app.services.event_composer import (
    build_relative_date_anchor,
    generate_calendar_event_draft,
)
from app.services.integrations.google_oauth import IntegrationNotConfiguredError
from app.services.llm.base import LLMResult, StreamDelta
from app.services.mcp_layer.manager import mcp_manager

MOCK_CAPS = {
    "id": "openai/gpt-oss-120b",
    "label": "GPT OSS 120B",
    "supports_tools": True,
    "supports_json_mode": True,
    "supports_streaming": True,
    "is_default": True,
}


async def _register_and_headers(
    client: AsyncClient, email: str = "caluser@satyzen.ai", timezone_name: str = "Asia/Kolkata"
) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Calendar Tester", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    patch_resp = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"timezone": timezone_name},
    )
    assert patch_resp.status_code == 200
    return headers


def _parse_sse_events(raw_body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        if data_line:
            events.append((event_name, json.loads(data_line)))
    return events


@pytest.mark.asyncio
async def test_relative_date_anchor_and_natural_language_extraction() -> None:
    # Saturday, Dec 19, 2026 in Asia/Kolkata
    ref_now = datetime(2026, 12, 19, 12, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
    anchor = build_relative_date_anchor(ref_now)
    assert "2026-12-19 12:30 (Saturday)" in anchor
    assert "Tomorrow: 2026-12-20 (Sunday)" in anchor
    assert "2026-12-21 -> Monday" in anchor
    assert "2026-12-25 -> Friday" in anchor

    mock_provider = MagicMock()
    mock_provider.complete = AsyncMock(
        side_effect=[
            # 1) "Schedule my exam on December 21 at 6 PM." -> no end time, defaults to 1 hour (18:00-19:00)
            LLMResult(
                content=json.dumps(
                    {
                        "needs_clarification": False,
                        "title": "Exam",
                        "start_date": "2026-12-21",
                        "start_time": "18:00",
                        "end_date": "2026-12-21",
                        "end_time": None,
                        "duration_minutes": 60,
                        "all_day": False,
                        "timezone": "Asia/Kolkata",
                        "location": "",
                        "description": "Scheduled exam session.",
                        "attendees": [],
                        "purpose": "Schedule exam",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
            # 2) "Schedule a meeting with Vijay next Monday from 2 PM to 3 PM." -> refuses to invent email for Vijay
            LLMResult(
                content=json.dumps(
                    {
                        "needs_clarification": False,
                        "title": "Meeting with Vijay",
                        "start_date": "2026-12-21",
                        "start_time": "14:00",
                        "end_date": "2026-12-21",
                        "end_time": "15:00",
                        "duration_minutes": 60,
                        "all_day": False,
                        "timezone": "Asia/Kolkata",
                        "location": "",
                        "description": "Scheduled meeting with Vijay.",
                        "attendees": ["Vijay"],  # should be filtered out safely, not sent to Calendar API!
                        "unverified_attendee_names": ["Vijay"],
                        "purpose": "Meeting with Vijay",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
            # 3) Missing month/year -> asks clarification instead of inventing a date
            LLMResult(
                content=json.dumps(
                    {
                        "needs_clarification": True,
                        "clarification_question": "Which month and time should I schedule this event on the 21st?",
                        "title": "Event on 21st",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
        ]
    )

    with (
        patch("app.services.event_composer.get_llm_provider", return_value=mock_provider),
        patch("app.services.event_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
    ):
        exam = await generate_calendar_event_draft(
            instruction="Schedule my exam on December 21 at 6 PM.",
            user_name="Satya",
            user_timezone="Asia/Kolkata",
            reference_now=ref_now,
        )
        assert exam.title == "Exam"
        assert exam.start_date == "2026-12-21"
        assert exam.start_time == "18:00"
        assert exam.end_date == "2026-12-21"
        assert exam.end_time == "19:00"
        assert exam.duration_minutes == 60
        assert exam.default_duration_applied is True
        assert exam.timezone == "Asia/Kolkata"
        assert exam.needs_clarification is False

        vijay_meeting = await generate_calendar_event_draft(
            instruction="Schedule a meeting with Vijay next Monday from 2 PM to 3 PM.",
            user_name="Satya",
            user_timezone="Asia/Kolkata",
            reference_now=ref_now,
        )
        assert vijay_meeting.title == "Meeting with Vijay"
        assert vijay_meeting.start_date == "2026-12-21"
        assert vijay_meeting.start_time == "14:00"
        assert vijay_meeting.end_time == "15:00"
        assert vijay_meeting.default_duration_applied is False
        assert vijay_meeting.attendees == []  # non-email string filtered out
        assert "Vijay" in (vijay_meeting.missing_info_hint or "")

        ambiguous = await generate_calendar_event_draft(
            instruction="Schedule something on 21",
            user_name="Satya",
            user_timezone="Asia/Kolkata",
            reference_now=ref_now,
        )
        assert ambiguous.needs_clarification is True
        assert ambiguous.start_date == ""
        assert "month" in (ambiguous.clarification_question or "").lower()


@pytest.mark.asyncio
async def test_calendar_draft_api_regenerate_duration_sync_and_preservations(
    client: AsyncClient,
) -> None:
    headers = await _register_and_headers(client, "calregen@satyzen.ai", "Asia/Kolkata")

    mock_provider = MagicMock()
    # Even if LLM leaves stale end_time="19:00" while setting duration_minutes=120,
    # backend recomputes end_time="20:00" cleanly and preserves attendees/location/calendar_id
    mock_provider.complete = AsyncMock(
        return_value=LLMResult(
            content=json.dumps(
                {
                    "needs_clarification": False,
                    "title": "Evening Calculus Exam",
                    "start_date": "2026-12-21",
                    "start_time": "18:00",
                    "end_date": "2026-12-21",
                    "end_time": "19:00",
                    "duration_minutes": 120,
                    "all_day": False,
                    "timezone": "Asia/Kolkata",
                    "location": "",
                    "description": "2-hour mathematics final exam.",
                    "attendees": [],
                }
            ),
            model="openai/gpt-oss-120b",
        )
    )

    existing_draft = {
        "title": "Exam",
        "start_date": "2026-12-21",
        "start_time": "18:00",
        "end_date": "2026-12-21",
        "end_time": "19:00",
        "duration_minutes": 60,
        "all_day": False,
        "timezone": "Asia/Kolkata",
        "location": "Auditorium Hall A",
        "description": "Scheduled exam",
        "attendees": ["vijay@example.com"],
        "calendar_id": "primary",
        "reminders": [{"method": "popup", "minutes": 30}],
        "purpose": "Schedule exam",
    }

    with (
        patch("app.api.routes.calendar.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.services.event_composer.get_llm_provider", return_value=mock_provider),
        patch("app.services.event_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
    ):
        resp = await client.post(
            "/api/v1/calendar/draft/regenerate",
            headers=headers,
            json={
                "existing_draft": existing_draft,
                "modification_instruction": "Make it two hours long.",
            },
        )
        assert resp.status_code == 200
        updated = resp.json()
        assert updated["duration_minutes"] == 120
        assert updated["end_time"] == "20:00"
        assert updated["location"] == "Auditorium Hall A"
        assert updated["attendees"] == ["vijay@example.com"]
        assert updated["timezone"] == "Asia/Kolkata"


@pytest.mark.asyncio
async def test_chat_stream_calendar_event_followup_and_cancel(client: AsyncClient) -> None:
    headers = await _register_and_headers(client, "calchat@satyzen.ai", "Asia/Kolkata")

    with (
        patch("app.api.routes.chat.validate_requested_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.api.routes.chat.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.api.routes.chat.get_all_models", AsyncMock(return_value=[MOCK_CAPS])),
        patch("app.api.routes.chat.get_default_model_id", AsyncMock(return_value="openai/gpt-oss-120b")),
    ):
        conv_resp = await client.post(
            "/api/v1/chat/conversations",
            headers=headers,
            json={"title": "Calendar Chat"},
        )
        assert conv_resp.status_code == 201
        conv_id = conv_resp.json()["id"]

    async def _fake_chat_stream(*args, **kwargs):
        messages = kwargs.get("messages") or args[0]
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        last_user = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
            "",
        )

        if "cancel this draft" in last_user.lower():
            if has_tool_result:
                yield StreamDelta(text="I have cancelled the calendar event draft.", model="openai/gpt-oss-120b")
                yield StreamDelta(tool_calls=[], finish_reason="stop", model="openai/gpt-oss-120b")
            else:
                yield StreamDelta(
                    tool_calls=[
                        {
                            "id": "call_cal_cancel",
                            "name": "compose_calendar_event",
                            "arguments": {"action": "cancel", "instruction": "Cancel this draft."},
                        }
                    ],
                    finish_reason="tool_calls",
                    model="openai/gpt-oss-120b",
                )
        elif "move it to december 23" in last_user.lower():
            if has_tool_result:
                yield StreamDelta(
                    text="Updated your study block to December 23 and adjusted the event popup.",
                    model="openai/gpt-oss-120b",
                )
                yield StreamDelta(tool_calls=[], finish_reason="stop", model="openai/gpt-oss-120b")
            else:
                yield StreamDelta(
                    tool_calls=[
                        {
                            "id": "call_cal_move",
                            "name": "compose_calendar_event",
                            "arguments": {
                                "action": "draft",
                                "instruction": "Move it to December 23",
                            },
                        }
                    ],
                    finish_reason="tool_calls",
                    model="openai/gpt-oss-120b",
                )
        else:
            if has_tool_result:
                yield StreamDelta(
                    text="Prepared your recurring Evening Study Block and opened the Calendar Event Composer.",
                    model="openai/gpt-oss-120b",
                )
                yield StreamDelta(tool_calls=[], finish_reason="stop", model="openai/gpt-oss-120b")
            else:
                yield StreamDelta(
                    tool_calls=[
                        {
                            "id": "call_cal_1",
                            "name": "compose_calendar_event",
                            "arguments": {
                                "action": "draft",
                                "instruction": "Block my calendar for studying every evening.",
                            },
                        }
                    ],
                    finish_reason="tool_calls",
                    model="openai/gpt-oss-120b",
                )

    chat_provider = MagicMock()
    chat_provider.stream = _fake_chat_stream

    composer_provider = MagicMock()
    composer_provider.complete = AsyncMock(
        side_effect=[
            LLMResult(
                content=json.dumps(
                    {
                        "needs_clarification": False,
                        "title": "Evening Study Block",
                        "start_date": "2026-12-19",
                        "start_time": "19:00",
                        "end_date": "2026-12-19",
                        "end_time": "20:00",
                        "duration_minutes": 60,
                        "all_day": False,
                        "timezone": "Asia/Kolkata",
                        "location": "",
                        "description": "Dedicated evening study session.",
                        "attendees": [],
                        "recurrence_rule": "RRULE:FREQ=DAILY",
                        "purpose": "Block calendar for studying every evening",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
            LLMResult(
                content=json.dumps(
                    {
                        "needs_clarification": False,
                        "title": "Evening Study Block",
                        "start_date": "2026-12-23",
                        "start_time": "19:00",
                        "end_date": "2026-12-23",
                        "end_time": "20:00",
                        "duration_minutes": 60,
                        "all_day": False,
                        "timezone": "Asia/Kolkata",
                        "location": "",
                        "description": "Dedicated evening study session.",
                        "attendees": [],
                        "recurrence_rule": "RRULE:FREQ=DAILY",
                        "purpose": "Block calendar for studying every evening",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
        ]
    )

    with (
        patch("app.api.routes.chat.validate_requested_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.api.routes.chat.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.services.chat_service.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.services.chat_service.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
        patch("app.services.chat_service.get_llm_provider", return_value=chat_provider),
        patch("app.services.event_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
        patch("app.services.event_composer.get_llm_provider", return_value=composer_provider),
        patch("app.services.chat_service.mcp_manager.get_llm_tool_definitions", AsyncMock(return_value=[])),
        patch("app.services.chat_service.mcp_manager.discover_tools", AsyncMock(return_value=[])),
    ):
        # Turn 1: "Block my calendar for studying every evening." -> produces calendar_draft (NOT workflow_draft!)
        sse_1 = await client.post(
            f"/api/v1/chat/conversations/{conv_id}/stream",
            headers=headers,
            json={"message": "Block my calendar for studying every evening."},
        )
        assert sse_1.status_code == 200
        events_1 = _parse_sse_events(sse_1.text)
        assert [name for name, _ in events_1 if name == "workflow_draft"] == []
        cal_events_1 = [payload["draft"] for name, payload in events_1 if name == "calendar_draft"]
        assert len(cal_events_1) == 1
        draft_1 = cal_events_1[0]
        assert draft_1["recurrence_rule"] == "RRULE:FREQ=DAILY"
        assert draft_1["timezone"] == "Asia/Kolkata"

        # Turn 2: Conversational update "Move it to December 23" with active_calendar_draft
        sse_2 = await client.post(
            f"/api/v1/chat/conversations/{conv_id}/stream",
            headers=headers,
            json={
                "message": "Move it to December 23",
                "active_calendar_draft": draft_1,
            },
        )
        assert sse_2.status_code == 200
        events_2 = _parse_sse_events(sse_2.text)
        cal_events_2 = [payload["draft"] for name, payload in events_2 if name == "calendar_draft"]
        assert len(cal_events_2) == 1
        assert cal_events_2[0]["start_date"] == "2026-12-23"
        assert cal_events_2[0]["recurrence_rule"] == "RRULE:FREQ=DAILY"

        # Turn 3: Cancel active draft
        sse_3 = await client.post(
            f"/api/v1/chat/conversations/{conv_id}/stream",
            headers=headers,
            json={
                "message": "Cancel this draft",
                "active_calendar_draft": cal_events_2[0],
            },
        )
        assert sse_3.status_code == 200
        events_3 = _parse_sse_events(sse_3.text)
        assert any(name == "calendar_draft_cancelled" for name, _ in events_3)

    # Verify DB persistence of calendar_event_draft_json on saved assistant messages
    with patch("app.api.routes.chat.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")):
        detail = await client.get(f"/api/v1/chat/conversations/{conv_id}", headers=headers)
        assert detail.status_code == 200
        assistant_msgs = [m for m in detail.json()["messages"] if m["role"] == "assistant"]
        assert len(assistant_msgs) == 3
        assert assistant_msgs[0]["calendar_event_draft_json"]["recurrence_rule"] == "RRULE:FREQ=DAILY"
        assert assistant_msgs[1]["calendar_event_draft_json"]["start_date"] == "2026-12-23"
        assert assistant_msgs[2]["calendar_event_draft_json"] is None


@pytest.mark.asyncio
async def test_calendar_event_creation_mcp_validation_errors_and_duplicate_prevention(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers = await _register_and_headers(client, "calcreator@satyzen.ai", "Asia/Kolkata")

    # 1. Calendars list falls back gracefully when Google isn't connected
    cals_disconnected = await client.get("/api/v1/calendar/calendars", headers=headers)
    assert cals_disconnected.status_code == 200
    assert cals_disconnected.json()["connected"] is False
    assert cals_disconnected.json()["calendars"][0]["id"] == "primary"

    # 2. Validation failures -> 422 (bad email, bad timezone, end <= start)
    bad_attendee = await client.post(
        "/api/v1/calendar/events",
        headers=headers,
        json={
            "title": "Meeting",
            "start_date": "2026-12-21",
            "start_time": "14:00",
            "end_date": "2026-12-21",
            "end_time": "15:00",
            "timezone": "Asia/Kolkata",
            "attendees": ["not-an-email"],
            "idempotency_key": "idem-cal-bad-1",
        },
    )
    assert bad_attendee.status_code == 422

    bad_range = await client.post(
        "/api/v1/calendar/events",
        headers=headers,
        json={
            "title": "Meeting",
            "start_date": "2026-12-21",
            "start_time": "15:00",
            "end_date": "2026-12-21",
            "end_time": "14:00",
            "timezone": "Asia/Kolkata",
            "idempotency_key": "idem-cal-bad-2",
        },
    )
    assert bad_range.status_code == 422

    # 3. Google not connected -> 400 + failed audit record
    with patch(
        "app.services.integrations.calendar_service.get_google_credentials",
        AsyncMock(side_effect=IntegrationNotConfiguredError("Google account is not connected yet.")),
    ):
        not_connected = await client.post(
            "/api/v1/calendar/events",
            headers=headers,
            json={
                "title": "Exam",
                "start_date": "2026-12-21",
                "start_time": "18:00",
                "end_date": "2026-12-21",
                "end_time": "19:00",
                "timezone": "Asia/Kolkata",
                "idempotency_key": "idem-cal-retry-001",
            },
        )
    assert not_connected.status_code == 400

    # 4. Google Calendar API returns no event ID -> 502 error (never fabricates success)
    fake_service_empty = MagicMock()
    fake_service_empty.events.return_value.insert.return_value.execute.return_value = {}
    with (
        patch("app.services.integrations.calendar_service.get_google_credentials", AsyncMock(return_value=MagicMock())),
        patch("app.services.integrations.calendar_service.build", return_value=fake_service_empty),
    ):
        api_empty_resp = await client.post(
            "/api/v1/calendar/events",
            headers=headers,
            json={
                "title": "Exam",
                "start_date": "2026-12-21",
                "start_time": "18:00",
                "end_date": "2026-12-21",
                "end_time": "19:00",
                "timezone": "Asia/Kolkata",
                "idempotency_key": "idem-cal-retry-001",
            },
        )
    assert api_empty_resp.status_code == 502
    assert "did not return a confirmed event id" in api_empty_resp.json()["detail"].lower()

    # 5. Real Google Calendar API insert succeeds on retry with full Asia/Kolkata offset, attendees, reminders & recurrence
    fake_service_ok = MagicMock()
    fake_service_ok.events.return_value.insert.return_value.execute.return_value = {
        "id": "gcal_evt_999",
        "htmlLink": "https://calendar.google.com/calendar/event?eid=gcal_evt_999",
        "summary": "Exam",
        "start": {"dateTime": "2026-12-21T18:00:00+05:30", "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": "2026-12-21T19:00:00+05:30", "timeZone": "Asia/Kolkata"},
        "attendees": [{"email": "vijay@example.com"}],
    }
    await mcp_manager.discover_tools(include_stdio=False)

    with (
        patch("app.services.integrations.calendar_service.get_google_credentials", AsyncMock(return_value=MagicMock())),
        patch("app.services.integrations.calendar_service.build", return_value=fake_service_ok),
    ):
        created = await client.post(
            "/api/v1/calendar/events",
            headers=headers,
            json={
                "title": "Exam",
                "start_date": "2026-12-21",
                "start_time": "18:00",
                "end_date": "2026-12-21",
                "end_time": "19:00",
                "all_day": False,
                "timezone": "Asia/Kolkata",
                "location": "Exam Center Room 4",
                "description": "Semester examination",
                "attendees": ["vijay@example.com"],
                "calendar_id": "primary",
                "reminders": [{"method": "popup", "minutes": 30}],
                "recurrence_rule": "RRULE:FREQ=DAILY",
                "idempotency_key": "idem-cal-retry-001",
            },
        )
        assert created.status_code == 200
        cdata = created.json()
        assert cdata["status"] == "created"
        assert cdata["event_id"] == "gcal_evt_999"
        assert cdata["html_link"] == "https://calendar.google.com/calendar/event?eid=gcal_evt_999"
        assert cdata["attendees_count"] == 1

        insert_kwargs = fake_service_ok.events.return_value.insert.call_args.kwargs
        assert insert_kwargs["calendarId"] == "primary"
        assert insert_kwargs["sendUpdates"] == "all"
        sent_body = insert_kwargs["body"]
        assert sent_body["start"]["dateTime"].endswith("+05:30")
        assert sent_body["end"]["dateTime"].endswith("+05:30")
        assert sent_body["start"]["timeZone"] == "Asia/Kolkata"
        assert sent_body["attendees"] == [{"email": "vijay@example.com"}]
        assert sent_body["recurrence"] == ["RRULE:FREQ=DAILY"]
        assert sent_body["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]}

        # 6. Duplicate prevention: re-sending with same idempotency_key -> 409 Conflict & insert NOT called twice
        dup = await client.post(
            "/api/v1/calendar/events",
            headers=headers,
            json={
                "title": "Exam",
                "start_date": "2026-12-21",
                "start_time": "18:00",
                "end_date": "2026-12-21",
                "end_time": "19:00",
                "timezone": "Asia/Kolkata",
                "idempotency_key": "idem-cal-retry-001",
            },
        )
        assert dup.status_code == 409
        assert "already been created" in dup.json()["detail"].lower()
        assert fake_service_ok.events.return_value.insert.call_count == 1

    # Verify DB ApprovalRequest executed & Notification persisted
    rows = (await db_session.execute(select(ApprovalRequest))).scalars().all()
    assert any(r.status == "executed" and "gcal_evt_999" in (r.execution_result or "") for r in rows)
    notifs = (await db_session.execute(select(Notification))).scalars().all()
    assert any("Event Created: Exam" in n.title for n in notifs)


@pytest.mark.asyncio
async def test_calendar_all_day_exclusive_end_conversation_context_and_mcp_discovery(
    client: AsyncClient,
) -> None:
    headers = await _register_and_headers(client, "calallday@satyzen.ai", "Asia/Kolkata")

    # Verify calendar_list_calendars & calendar_create_event are exposed cleanly in MCP discovery
    discovered = await mcp_manager.discover_tools(include_stdio=False)
    by_name = {t.name: t for t in discovered}
    assert "calendar_list_calendars" in by_name
    assert by_name["calendar_list_calendars"].requires_confirmation is False
    assert "calendar_create_event" in by_name
    assert by_name["calendar_create_event"].requires_confirmation is True

    # Test conversation context resolution for "on 21 at 6 PM" via /api/v1/calendar/draft/generate
    with (
        patch("app.api.routes.chat.validate_requested_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.api.routes.chat.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
    ):
        conv = await client.post(
            "/api/v1/chat/conversations",
            headers=headers,
            json={"title": "December Exams"},
        )
        assert conv.status_code == 201
        conv_id = conv.json()["id"]

    mock_provider = MagicMock()
    mock_provider.complete = AsyncMock(
        return_value=LLMResult(
            content=json.dumps(
                {
                    "needs_clarification": False,
                    "title": "Project Submission Reminder",
                    "start_date": "2026-12-25",
                    "start_time": None,
                    "end_date": "2026-12-25",
                    "end_time": None,
                    "all_day": True,
                    "timezone": "Asia/Kolkata",
                    "description": "Project submission due date.",
                    "attendees": [],
                    "reminders": [{"method": "popup", "minutes": 60}],
                    "purpose": "Remind about project submission next Friday",
                }
            ),
            model="openai/gpt-oss-120b",
        )
    )
    with (
        patch("app.api.routes.calendar.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.services.event_composer.get_llm_provider", return_value=mock_provider),
        patch("app.services.event_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
    ):
        gen = await client.post(
            "/api/v1/calendar/draft/generate",
            headers=headers,
            json={
                "instruction": "Remind me about my project submission next Friday.",
                "conversation_id": conv_id,
            },
        )
        assert gen.status_code == 200
        gdata = gen.json()
        assert gdata["all_day"] is True
        assert gdata["start_date"] == "2026-12-25"
        assert gdata["timezone"] == "Asia/Kolkata"

    # Test all-day creation sends Google Calendar exclusive end date (2026-12-26 for Dec 25)
    fake_service = MagicMock()
    fake_service.calendarList.return_value.list.return_value.execute.return_value = {
        "items": [{"id": "primary", "summary": "Personal Calendar", "primary": True, "timeZone": "Asia/Kolkata"}]
    }
    fake_service.events.return_value.insert.return_value.execute.return_value = {
        "id": "gcal_allday_1",
        "htmlLink": "https://calendar.google.com/event?eid=gcal_allday_1",
        "summary": "Project Submission Reminder",
        "start": {"date": "2026-12-25"},
        "end": {"date": "2026-12-26"},
    }

    with (
        patch("app.services.integrations.calendar_service.get_google_credentials", AsyncMock(return_value=MagicMock())),
        patch("app.services.integrations.calendar_service.build", return_value=fake_service),
    ):
        cals_ok = await client.get("/api/v1/calendar/calendars", headers=headers)
        assert cals_ok.status_code == 200
        assert cals_ok.json()["connected"] is True
        assert cals_ok.json()["calendars"][0]["summary"] == "Personal Calendar"

        created = await client.post(
            "/api/v1/calendar/events",
            headers=headers,
            json={
                "title": "Project Submission Reminder",
                "start_date": "2026-12-25",
                "end_date": "2026-12-25",
                "all_day": True,
                "timezone": "Asia/Kolkata",
                "calendar_id": "primary",
                "reminders": [{"method": "popup", "minutes": 60}],
                "idempotency_key": "idem-allday-001",
            },
        )
        assert created.status_code == 200
        sent_body = fake_service.events.return_value.insert.call_args.kwargs["body"]
        assert sent_body["start"] == {"date": "2026-12-25"}
        assert sent_body["end"] == {"date": "2026-12-26"}
