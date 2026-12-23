"""Tests for smart AI Gmail email generation, regeneration, chat compose SSE, Gmail send, and duplicate prevention."""
import base64
import json
from email import message_from_bytes
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution import ApprovalRequest, Notification
from app.services.integrations.gmail_service import _build_mime_message, send_approved_email
from app.services.integrations.google_oauth import IntegrationNotConfiguredError
from app.services.llm.base import LLMResult, StreamDelta

MOCK_CAPS = {
    "id": "openai/gpt-oss-120b",
    "label": "GPT OSS 120B",
    "supports_tools": True,
    "supports_json_mode": True,
    "supports_streaming": True,
    "is_default": True,
}


async def _register_and_headers(client: AsyncClient, email: str = "composer@satyzen.ai") -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Satyzen Tester", "password": "Password123!"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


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
async def test_compose_generate_extracts_recipient_and_missing_recipient_hint(client: AsyncClient) -> None:
    headers = await _register_and_headers(client, "gen1@satyzen.ai")

    mock_provider = MagicMock()
    # First call: LLM leaves `to` empty even though instruction has an email -> backend extracts it safely
    mock_provider.complete = AsyncMock(
        side_effect=[
            LLMResult(
                content=json.dumps(
                    {
                        "to": "",
                        "cc": "",
                        "bcc": "",
                        "subject": "You're Invited: Project Sync & Catch-Up",
                        "body": "Hi Vijay,\n\nI would love to invite you to join us for a quick catch-up.\n\nBest regards,\nSatyzen Tester",
                        "tone": "friendly",
                        "purpose": "Send an invitation email",
                        "missing_info_hint": None,
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
            LLMResult(
                content=json.dumps(
                    {
                        "to": "",
                        "cc": "",
                        "bcc": "",
                        "subject": "Invitation to Connect",
                        "body": "Hi Vijay,\n\nHope you are doing well! I wanted to extend a warm invitation.\n\nWarm regards,\nSatyzen Tester",
                        "tone": "friendly",
                        "purpose": "Send an invitation to Vijay",
                        "missing_info_hint": "Please enter Vijay's email address in the To field.",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
        ]
    )

    with (
        patch("app.api.routes.gmail.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.services.email_composer.get_llm_provider", return_value=mock_provider),
        patch("app.services.email_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
    ):
        resp1 = await client.post(
            "/api/v1/gmail/compose/generate",
            headers=headers,
            json={"instruction": "Send an invitation email to devivijayapaila@gmail.com."},
        )
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert data1["to"] == "devivijayapaila@gmail.com"
        assert data1["subject"] == "You're Invited: Project Sync & Catch-Up"
        assert "Satyzen Tester" in data1["body"]
        assert data1["needs_recipient"] is False
        assert data1["missing_info_hint"] is None

        # Missing recipient case: "Send an invitation to Vijay."
        resp2 = await client.post(
            "/api/v1/gmail/compose/generate",
            headers=headers,
            json={"instruction": "Send an invitation to Vijay."},
        )
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["to"] == ""
        assert data2["subject"] == "Invitation to Connect"
        assert data2["body"]
        assert data2["needs_recipient"] is True
        assert "email address" in (data2["missing_info_hint"] or "").lower()


@pytest.mark.asyncio
async def test_compose_regenerate_preserves_recipient_and_purpose(client: AsyncClient) -> None:
    headers = await _register_and_headers(client, "regen@satyzen.ai")

    mock_provider = MagicMock()
    # Even if LLM omits `to` and `purpose` on regeneration, service preserves existing draft values
    mock_provider.complete = AsyncMock(
        return_value=LLMResult(
            content=json.dumps(
                {
                    "to": "",
                    "subject": "Quick Follow-Up: Software Engineering Interview",
                    "body": "Hi Hiring Team,\n\nThank you again for speaking with me. Looking forward to next steps!\n\nBest,\nSatyzen Tester",
                    "tone": "friendly",
                    "purpose": "",
                }
            ),
            model="openai/gpt-oss-120b",
        )
    )

    existing_draft = {
        "to": "recruiter@example.com",
        "cc": "coordinator@example.com",
        "bcc": "",
        "subject": "Thank you for the interview",
        "body": "Dear Hiring Team,\n\nThank you for your time today...",
        "tone": "professional",
        "purpose": "Write a follow-up email after my interview",
        "thread_id": "thr_abc_123",
        "in_reply_to": "<msg-1@mail.gmail.com>",
    }

    with (
        patch("app.api.routes.gmail.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.services.email_composer.get_llm_provider", return_value=mock_provider),
        patch("app.services.email_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
    ):
        resp = await client.post(
            "/api/v1/gmail/compose/regenerate",
            headers=headers,
            json={
                "existing_draft": existing_draft,
                "modification_instruction": "Make the message shorter and friendlier",
                "tone": "friendly",
            },
        )
        assert resp.status_code == 200
        updated = resp.json()
        assert updated["to"] == "recruiter@example.com"
        assert updated["cc"] == "coordinator@example.com"
        assert updated["purpose"] == "Write a follow-up email after my interview"
        assert updated["tone"] == "friendly"
        assert updated["thread_id"] == "thr_abc_123"
        assert updated["in_reply_to"] == "<msg-1@mail.gmail.com>"
        assert updated["subject"] == "Quick Follow-Up: Software Engineering Interview"


@pytest.mark.asyncio
async def test_chat_stream_compose_and_followup_refinement(client: AsyncClient) -> None:
    headers = await _register_and_headers(client, "chatcompose@satyzen.ai")

    with (
        patch("app.api.routes.chat.validate_requested_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.api.routes.chat.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")),
        patch("app.api.routes.chat.get_all_models", AsyncMock(return_value=[MOCK_CAPS])),
        patch("app.api.routes.chat.get_default_model_id", AsyncMock(return_value="openai/gpt-oss-120b")),
    ):
        conv_resp = await client.post(
            "/api/v1/chat/conversations",
            headers=headers,
            json={"title": "Email Compose Chat"},
        )
        assert conv_resp.status_code == 201
        conv_id = conv_resp.json()["id"]

    # Turn 1 & Turn 2 dynamic fake stream (called twice per turn: tool request -> final text)
    async def _fake_chat_stream(*args, **kwargs):
        messages = kwargs.get("messages") or args[0]
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        last_user = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
            "",
        )

        if "more professional" in last_user.lower():
            if has_tool_result:
                yield StreamDelta(
                    text="I updated the open draft with a more professional tone.",
                    model="openai/gpt-oss-120b",
                )
                yield StreamDelta(tool_calls=[], finish_reason="stop", model="openai/gpt-oss-120b")
            else:
                yield StreamDelta(
                    tool_calls=[
                        {
                            "id": "call_compose_2",
                            "name": "compose_gmail_email",
                            "arguments": {
                                "instruction": "Make this email more professional",
                                "tone": "professional",
                            },
                        }
                    ],
                    finish_reason="tool_calls",
                    model="openai/gpt-oss-120b",
                )
        else:
            if has_tool_result:
                yield StreamDelta(
                    text="I have prepared your invitation email in the compose window.",
                    model="openai/gpt-oss-120b",
                )
                yield StreamDelta(tool_calls=[], finish_reason="stop", model="openai/gpt-oss-120b")
            else:
                yield StreamDelta(
                    tool_calls=[
                        {
                            "id": "call_compose_1",
                            "name": "compose_gmail_email",
                            "arguments": {
                                "instruction": "Send an invitation email to devivijayapaila@gmail.com.",
                                "recipient_email": "devivijayapaila@gmail.com",
                                "tone": "friendly",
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
                        "to": "devivijayapaila@gmail.com",
                        "cc": "",
                        "bcc": "",
                        "subject": "Invitation: Let's Catch Up!",
                        "body": "Hi Vijay,\n\nWould love to catch up soon!\n\nCheers,\nSatyzen Tester",
                        "tone": "friendly",
                        "purpose": "Send an invitation email",
                    }
                ),
                model="openai/gpt-oss-120b",
            ),
            LLMResult(
                content=json.dumps(
                    {
                        "to": "devivijayapaila@gmail.com",
                        "cc": "",
                        "bcc": "",
                        "subject": "Invitation for Discussion",
                        "body": "Dear Vijay,\n\nI would like to formally invite you to connect at your earliest convenience.\n\nSincerely,\nSatyzen Tester",
                        "tone": "professional",
                        "purpose": "Send an invitation email",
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
        patch("app.services.email_composer.get_model_capabilities", AsyncMock(return_value=MOCK_CAPS)),
        patch("app.services.email_composer.get_llm_provider", return_value=composer_provider),
        patch("app.services.chat_service.mcp_manager.get_llm_tool_definitions", AsyncMock(return_value=[])),
        patch("app.services.chat_service.mcp_manager.discover_tools", AsyncMock(return_value=[])),
    ):
        sse_1 = await client.post(
            f"/api/v1/chat/conversations/{conv_id}/stream",
            headers=headers,
            json={"message": "Send an invitation email to devivijayapaila@gmail.com."},
        )
        assert sse_1.status_code == 200
        events_1 = _parse_sse_events(sse_1.text)
        draft_events_1 = [payload["draft"] for name, payload in events_1 if name == "email_draft"]
        assert len(draft_events_1) == 1
        first_draft = draft_events_1[0]
        assert first_draft["to"] == "devivijayapaila@gmail.com"
        assert first_draft["subject"] == "Invitation: Let's Catch Up!"
        done_events_1 = [payload for name, payload in events_1 if name == "done"]
        assert done_events_1[0]["email_draft"]["to"] == "devivijayapaila@gmail.com"

        # Turn 2: Modify existing draft professionally
        sse_2 = await client.post(
            f"/api/v1/chat/conversations/{conv_id}/stream",
            headers=headers,
            json={
                "message": "Make this email more professional",
                "active_email_draft": first_draft,
            },
        )
        assert sse_2.status_code == 200
        events_2 = _parse_sse_events(sse_2.text)
        draft_events_2 = [payload["draft"] for name, payload in events_2 if name == "email_draft"]
        assert len(draft_events_2) == 1
        second_draft = draft_events_2[0]
        assert second_draft["to"] == "devivijayapaila@gmail.com"
        assert second_draft["tone"] == "professional"
        assert second_draft["purpose"] == "Send an invitation email"
        assert second_draft["subject"] == "Invitation for Discussion"

    # Verify DB persistence of email_draft_json on assistant messages
    with patch("app.api.routes.chat.resolve_valid_model", AsyncMock(return_value="openai/gpt-oss-120b")):
        detail = await client.get(f"/api/v1/chat/conversations/{conv_id}", headers=headers)
        assert detail.status_code == 200
        assistant_msgs = [m for m in detail.json()["messages"] if m["role"] == "assistant"]
        assert len(assistant_msgs) == 2
        assert assistant_msgs[0]["email_draft_json"]["subject"] == "Invitation: Let's Catch Up!"
        assert assistant_msgs[1]["email_draft_json"]["tone"] == "professional"


@pytest.mark.asyncio
async def test_gmail_send_success_validation_attachments_and_duplicate_prevention(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers = await _register_and_headers(client, "sender@satyzen.ai")

    # 1. Invalid email validation -> 422
    bad_email = await client.post(
        "/api/v1/gmail/send",
        headers=headers,
        json={
            "to": "not-an-email",
            "subject": "Test",
            "body": "Hello",
            "idempotency_key": "idem-invalid-001",
        },
    )
    assert bad_email.status_code == 422

    # 2. Oversized attachment (>5 MB) -> 422
    too_big_b64 = base64.b64encode(b"A" * (5 * 1024 * 1024 + 10)).decode("ascii")
    bad_attach = await client.post(
        "/api/v1/gmail/send",
        headers=headers,
        json={
            "to": "devivijayapaila@gmail.com",
            "subject": "Big Attachment",
            "body": "Hello",
            "idempotency_key": "idem-big-001",
            "attachments": [
                {
                    "filename": "big.bin",
                    "content_type": "application/octet-stream",
                    "content_base64": too_big_b64,
                }
            ],
        },
    )
    assert bad_attach.status_code == 422

    # 3. Google not configured -> 400 + ApprovalRequest failed (allows retry later)
    mock_send = AsyncMock(side_effect=IntegrationNotConfiguredError("Connect Google in Integrations first."))
    with patch("app.api.routes.gmail.send_approved_email", mock_send):
        unconfig = await client.post(
            "/api/v1/gmail/send",
            headers=headers,
            json={
                "to": "devivijayapaila@gmail.com",
                "cc": "team@satyzen.ai",
                "subject": "Project Invite",
                "body": "Please join our review call.",
                "thread_id": "thr_99",
                "in_reply_to": "<msg-0@mail.gmail.com>",
                "idempotency_key": "idem-compose-001",
            },
        )
    assert unconfig.status_code == 400

    # 4. Gmail delivery API error -> 502 + failed status, and retry with same key is allowed
    mock_send_fail = AsyncMock(side_effect=RuntimeError("Gmail transport timeout"))
    with patch("app.api.routes.gmail.send_approved_email", mock_send_fail):
        failed = await client.post(
            "/api/v1/gmail/send",
            headers=headers,
            json={
                "to": "devivijayapaila@gmail.com",
                "subject": "Project Invite",
                "body": "Please join our review call.",
                "idempotency_key": "idem-compose-002",
            },
        )
    assert failed.status_code == 502

    # Retry idem-compose-002 now succeeds with attachment & returns Gmail IDs
    sample_b64 = base64.b64encode(b"Hello attachment").decode("ascii")
    mock_send_ok = AsyncMock(
        return_value={"status": "sent", "message_id": "gmail_msg_42", "thread_id": "thr_42"}
    )
    with patch("app.api.routes.gmail.send_approved_email", mock_send_ok):
        sent = await client.post(
            "/api/v1/gmail/send",
            headers=headers,
            json={
                "to": "devivijayapaila@gmail.com",
                "cc": "cc@example.com",
                "bcc": "bcc@example.com",
                "subject": "Project Invite",
                "body": "Please join our review call.",
                "thread_id": "thr_42",
                "in_reply_to": "<orig@mail.gmail.com>",
                "idempotency_key": "idem-compose-002",
                "attachments": [
                    {
                        "filename": "agenda.txt",
                        "content_type": "text/plain",
                        "content_base64": sample_b64,
                    }
                ],
            },
        )
        assert sent.status_code == 200
        sent_data = sent.json()
        assert sent_data["status"] == "sent"
        assert sent_data["message_id"] == "gmail_msg_42"
        assert sent_data["thread_id"] == "thr_42"
        assert mock_send_ok.await_count == 1
        call_kwargs = mock_send_ok.await_args.kwargs
        assert call_kwargs["to"] == "devivijayapaila@gmail.com"
        assert call_kwargs["cc"] == "cc@example.com"
        assert call_kwargs["bcc"] == "bcc@example.com"
        assert call_kwargs["thread_id"] == "thr_42"
        assert len(call_kwargs["attachments"]) == 1
        assert call_kwargs["attachments"][0]["filename"] == "agenda.txt"

        # 5. Duplicate send prevention: re-sending with same idempotency_key returns 409 & never re-calls Gmail
        dup = await client.post(
            "/api/v1/gmail/send",
            headers=headers,
            json={
                "to": "devivijayapaila@gmail.com",
                "subject": "Project Invite",
                "body": "Please join our review call.",
                "idempotency_key": "idem-compose-002",
            },
        )
        assert dup.status_code == 409
        assert "already been sent" in dup.json()["detail"].lower()
        assert mock_send_ok.await_count == 1

    # Verify ApprovalRequest audit row & Notification persisted
    rows = (await db_session.execute(select(ApprovalRequest))).scalars().all()
    assert any(r.status == "executed" and "gmail_msg_42" in (r.execution_result or "") for r in rows)
    notifs = (await db_session.execute(select(Notification))).scalars().all()
    assert any("Email Sent: Project Invite" in n.title for n in notifs)


@pytest.mark.asyncio
async def test_gmail_service_mime_headers_and_strict_message_id_verification(
    db_session: AsyncSession,
) -> None:
    sample_b64 = base64.b64encode(b"Agenda line").decode("ascii")
    raw_msg = _build_mime_message(
        to="devivijayapaila@gmail.com",
        cc="cc@example.com",
        bcc="bcc@example.com",
        subject="Meeting Invitation",
        body="Hello Vijay, let's meet tomorrow.",
        in_reply_to="<ref-1@mail.gmail.com>",
        attachments=[
            {
                "filename": "notes.txt",
                "content_type": "text/plain",
                "content_base64": sample_b64,
            }
        ],
    )
    decoded = message_from_bytes(raw_msg.as_bytes())
    assert decoded["To"] == "devivijayapaila@gmail.com"
    assert decoded["Cc"] == "cc@example.com"
    assert decoded["Bcc"] == "bcc@example.com"
    assert decoded["Subject"] == "Meeting Invitation"
    assert decoded["In-Reply-To"] == "<ref-1@mail.gmail.com>"
    assert decoded["References"] == "<ref-1@mail.gmail.com>"
    assert decoded.is_multipart()

    # If Gmail API omits message id in response, send_approved_email refuses to claim success
    fake_service = MagicMock()
    fake_service.users.return_value.messages.return_value.send.return_value.execute.return_value = {}
    with (
        patch("app.services.integrations.gmail_service.get_google_credentials", AsyncMock(return_value=MagicMock())),
        patch("app.services.integrations.gmail_service.build", return_value=fake_service),
    ):
        with pytest.raises(RuntimeError, match="did not return a confirmed message ID"):
            await send_approved_email(
                db=db_session,
                user_id="00000000-0000-0000-0000-000000000001",
                to="devivijayapaila@gmail.com",
                subject="Subject",
                body="Body",
            )
