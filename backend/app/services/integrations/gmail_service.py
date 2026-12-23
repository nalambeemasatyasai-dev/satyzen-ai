"""Real Gmail API service (read, search, draft, and explicit-approval-only send)."""
import asyncio
import base64
import uuid
from email.message import EmailMessage
from typing import Any, Optional

from googleapiclient.discovery import build
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.gmail import parse_and_validate_email_list
from app.services.integrations.google_oauth import get_google_credentials


def _extract_headers(headers: list[dict[str, str]]) -> dict[str, str]:
    wanted = {"from", "to", "subject", "date", "message-id"}
    out: dict[str, str] = {}
    for h in headers:
        name = h.get("name", "").lower()
        if name in wanted:
            out[name] = h.get("value", "")
    return out


def _extract_body(payload: dict[str, Any]) -> str:
    if not payload:
        return ""
    body_data = payload.get("body", {}).get("data")
    if body_data and payload.get("mimeType", "").startswith("text/plain"):
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
    for part in payload.get("parts") or []:
        mime = part.get("mimeType", "")
        if mime == "text/plain" and part.get("body", {}).get("data"):
            return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
        nested = _extract_body(part)
        if nested:
            return nested
    if body_data:
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
    return ""


def _build_mime_message(
    to: str,
    subject: str,
    body: str,
    cc: Optional[str] = None,
    bcc: Optional[str] = None,
    in_reply_to: Optional[str] = None,
    attachments: Optional[list[dict[str, str]]] = None,
) -> EmailMessage:
    parse_and_validate_email_list(to, required=True)
    parse_and_validate_email_list(cc, required=False)
    parse_and_validate_email_list(bcc, required=False)

    mime_msg = EmailMessage()
    mime_msg["To"] = to.strip()
    if cc and cc.strip():
        mime_msg["Cc"] = cc.strip()
    if bcc and bcc.strip():
        mime_msg["Bcc"] = bcc.strip()
    mime_msg["Subject"] = subject.strip()
    if in_reply_to and in_reply_to.strip():
        mime_msg["In-Reply-To"] = in_reply_to.strip()
        mime_msg["References"] = in_reply_to.strip()
    mime_msg.set_content(body)

    for att in attachments or []:
        raw_bytes = base64.b64decode(att["content_base64"])
        ctype = att.get("content_type") or "application/octet-stream"
        maintype, _, subtype = ctype.partition("/")
        if not subtype:
            maintype, subtype = "application", "octet-stream"
        mime_msg.add_attachment(
            raw_bytes,
            maintype=maintype,
            subtype=subtype,
            filename=att["filename"],
        )
    return mime_msg


async def list_emails(
    db: AsyncSession,
    user_id: uuid.UUID,
    query: str = "is:important OR is:unread",
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Fetch authorized Gmail messages matching a search query."""
    creds = await get_google_credentials(db, user_id)

    def _fetch() -> list[dict[str, Any]]:
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        res = (
            service.users()
            .messages()
            .list(userId="me", q=query, maxResults=min(max(max_results, 1), 25))
            .execute()
        )
        items = res.get("messages", [])
        summaries: list[dict[str, Any]] = []
        for item in items:
            msg = (
                service.users()
                .messages()
                .get(
                    userId="me",
                    id=item["id"],
                    format="metadata",
                    metadataHeaders=["From", "Subject", "Date", "Message-ID"],
                )
                .execute()
            )
            headers = _extract_headers(msg.get("payload", {}).get("headers", []))
            summaries.append(
                {
                    "id": msg["id"],
                    "thread_id": msg.get("threadId"),
                    "message_id_header": headers.get("message-id", ""),
                    "from": headers.get("from", "Unknown"),
                    "subject": headers.get("subject", "(No subject)"),
                    "date": headers.get("date", ""),
                    "snippet": msg.get("snippet", ""),
                    "labels": msg.get("labelIds", []),
                }
            )
        return summaries

    return await asyncio.to_thread(_fetch)


async def read_email_detail(
    db: AsyncSession,
    user_id: uuid.UUID,
    message_id: str,
) -> dict[str, Any]:
    """Read a specific authorized email's headers and decoded plain-text body."""
    creds = await get_google_credentials(db, user_id)

    def _fetch_one() -> dict[str, Any]:
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        msg = service.users().messages().get(userId="me", id=message_id, format="full").execute()
        payload = msg.get("payload", {})
        headers = _extract_headers(payload.get("headers", []))
        body = _extract_body(payload)
        return {
            "id": msg["id"],
            "thread_id": msg.get("threadId"),
            "message_id_header": headers.get("message-id", ""),
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", "(No subject)"),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "body": body[:6000],
        }

    return await asyncio.to_thread(_fetch_one)


async def create_email_draft(
    db: AsyncSession,
    user_id: uuid.UUID,
    to: str,
    subject: str,
    body: str,
    cc: Optional[str] = None,
    bcc: Optional[str] = None,
    thread_id: Optional[str] = None,
) -> dict[str, Any]:
    """Create a Gmail draft without sending it."""
    creds = await get_google_credentials(db, user_id)
    mime_msg = _build_mime_message(to=to, subject=subject, body=body, cc=cc, bcc=bcc)

    def _draft() -> dict[str, Any]:
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        encoded = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode("utf-8")
        msg_payload: dict[str, Any] = {"raw": encoded}
        if thread_id:
            msg_payload["threadId"] = thread_id
        draft = service.users().drafts().create(userId="me", body={"message": msg_payload}).execute()
        return {
            "draft_id": draft.get("id"),
            "message_id": draft.get("message", {}).get("id"),
            "to": to,
            "subject": subject,
            "status": "draft_created",
        }

    return await asyncio.to_thread(_draft)


async def send_approved_email(
    db: AsyncSession,
    user_id: uuid.UUID,
    to: str,
    subject: str,
    body: str,
    cc: Optional[str] = None,
    bcc: Optional[str] = None,
    thread_id: Optional[str] = None,
    in_reply_to: Optional[str] = None,
    attachments: Optional[list[dict[str, str]]] = None,
) -> dict[str, Any]:
    """Send an email via Gmail API. MUST only be called after explicit user confirmation."""
    creds = await get_google_credentials(db, user_id)
    mime_msg = _build_mime_message(
        to=to,
        subject=subject,
        body=body,
        cc=cc,
        bcc=bcc,
        in_reply_to=in_reply_to,
        attachments=attachments,
    )

    def _send() -> dict[str, Any]:
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        encoded = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode("utf-8")
        send_body: dict[str, Any] = {"raw": encoded}
        if thread_id and thread_id.strip():
            send_body["threadId"] = thread_id.strip()
        sent = service.users().messages().send(userId="me", body=send_body).execute()
        if not sent or not sent.get("id"):
            raise RuntimeError("Gmail API did not return a confirmed message ID.")
        return {
            "message_id": sent["id"],
            "thread_id": sent.get("threadId"),
            "to": to,
            "subject": subject,
            "status": "sent",
        }

    return await asyncio.to_thread(_send)
