"""Integration routes for Google OAuth 2.0 (Gmail + Calendar)."""
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models.integration import ConnectedIntegration
from app.models.user import User
from app.schemas.integration import (
    GoogleOAuthStartResponse,
    IntegrationStatusResponse,
)
from app.services.integrations.calendar_service import get_daily_schedule
from app.services.integrations.gmail_service import list_emails
from app.services.integrations.google_oauth import (
    IntegrationNotConfiguredError,
    build_google_authorization_url,
    exchange_google_code,
    verify_oauth_state,
)
from app.services.security.email_firewall import scan_and_sanitize_email_list

router = APIRouter(prefix="/integrations", tags=["Integrations"])


@router.get("", response_model=list[IntegrationStatusResponse])
async def get_integrations_status(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[IntegrationStatusResponse]:
    settings = get_settings()
    q = await db.execute(
        select(ConnectedIntegration).where(ConnectedIntegration.user_id == current_user.id)
    )
    existing = {row.provider: row for row in q.scalars().all()}

    google_row = existing.get("google")
    google_hint = (
        None
        if settings.is_google_configured
        else "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env (see docs/CREDENTIALS_GUIDE.md)."
    )
    google_status = IntegrationStatusResponse(
        id=google_row.id if google_row else None,
        provider="google",
        display_name="Google Workspace (Gmail & Calendar)",
        account_email=google_row.account_email if google_row else None,
        status=google_row.status if google_row else "disconnected",
        configured_on_server=settings.is_google_configured,
        scopes=google_row.scopes if google_row else [],
        last_synced_at=google_row.last_synced_at if google_row else None,
        setup_hint=google_hint,
    )

    groq_status = IntegrationStatusResponse(
        provider="groq",
        display_name="Groq AI Inference",
        status="connected" if settings.is_groq_configured else "disconnected",
        configured_on_server=settings.is_groq_configured,
        setup_hint=(
            None
            if settings.is_groq_configured
            else "Set GROQ_API_KEY from https://console.groq.com/keys in backend/.env."
        ),
    )

    return [groq_status, google_status]


@router.get("/google/start", response_model=GoogleOAuthStartResponse)
async def start_google_oauth(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> GoogleOAuthStartResponse:
    try:
        url, state = await build_google_authorization_url(db, current_user.id)
        return GoogleOAuthStartResponse(authorization_url=url, state=state)
    except IntegrationNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.get("/google/callback")
async def google_oauth_callback(
    db: Annotated[AsyncSession, Depends(get_db)],
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    settings = get_settings()
    base_redirect = f"{settings.frontend_url.rstrip('/')}/integrations"
    if error or not code or not state:
        err_param = quote(str(error or "oauth_cancelled"))
        return RedirectResponse(url=f"{base_redirect}?google_error={err_param}")

    try:
        user_id, nonce = verify_oauth_state(state)
        await exchange_google_code(db, user_id=user_id, nonce=nonce, code=code)
        return RedirectResponse(url=f"{base_redirect}?google=connected")
    except Exception as exc:
        err_param = quote(str(exc)[:180])
        return RedirectResponse(url=f"{base_redirect}?google_error={err_param}")


@router.delete("/google", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_google(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    q = await db.execute(
        select(ConnectedIntegration).where(
            ConnectedIntegration.user_id == current_user.id,
            ConnectedIntegration.provider == "google",
        )
    )
    row = q.scalar_one_or_none()
    if row:
        await db.delete(row)
        await db.commit()


@router.get("/gmail/preview")
async def preview_gmail(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        emails = await list_emails(db, current_user.id, query="is:important OR is:unread", max_results=5)
        sanitized, fw_summary = scan_and_sanitize_email_list(emails)
        return {"emails": sanitized, "firewall_summary": fw_summary}
    except IntegrationNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Gmail API error: {exc}") from exc


@router.get("/calendar/today")
async def preview_calendar_today(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        events = await get_daily_schedule(db, current_user.id, timezone_name=current_user.timezone or "UTC")
        return {"events": events}
    except IntegrationNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Google Calendar API error: {exc}"
        ) from exc
