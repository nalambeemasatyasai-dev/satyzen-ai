"""Real Google OAuth 2.0 flow with PKCE verifier persistence, encrypted storage, and auto-refresh."""
import asyncio
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import jwt
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decrypt_secret, encrypt_secret
from app.models.integration import ConnectedIntegration, OAuthCredential, OAuthSession

# Allow Google OAuth to return canonical/superset scopes when include_granted_scopes=true
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

logger = logging.getLogger(__name__)

GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]


class IntegrationNotConfiguredError(RuntimeError):
    """Raised when server-side OAuth credentials or user account connection are missing."""


class OAuthStateError(ValueError):
    """Raised when the OAuth state parameter is invalid, tampered with, or expired."""


class OAuthSessionError(RuntimeError):
    """Raised when the PKCE OAuth session or code_verifier is missing, expired, or already used."""


class OAuthExchangeError(RuntimeError):
    """Raised when exchanging the Google authorization code for tokens fails."""


def _client_config() -> dict:
    settings = get_settings()
    if not settings.is_google_configured:
        raise IntegrationNotConfiguredError(
            "Google OAuth is not configured on the server. Set GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET in backend/.env (see docs/CREDENTIALS_GUIDE.md)."
        )
    return {
        "web": {
            "client_id": settings.google_client_id.strip(),
            "client_secret": settings.google_client_secret.strip(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_redirect_uri.strip()],
        }
    }


async def build_google_authorization_url(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> tuple[str, str]:
    """Generate a Google OAuth 2.0 PKCE authorization URL and persist the encrypted code_verifier."""
    settings = get_settings()
    config = _client_config()
    redirect_uri = settings.google_redirect_uri.strip()

    flow = Flow.from_client_config(
        config,
        scopes=GOOGLE_SCOPES,
        redirect_uri=redirect_uri,
        autogenerate_code_verifier=True,
    )

    nonce = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    state_token = jwt.encode(
        {
            "sub": str(user_id),
            "nonce": nonce,
            "exp": expires_at,
            "purpose": "google_oauth",
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state_token,
    )

    if not flow.code_verifier:
        raise OAuthSessionError("PKCE code verifier was not generated for the authorization request.")

    oauth_session = OAuthSession(
        user_id=user_id,
        provider="google",
        nonce=nonce,
        code_verifier_encrypted=encrypt_secret(flow.code_verifier),
        redirect_uri=redirect_uri,
        expires_at=expires_at,
    )
    db.add(oauth_session)
    await db.commit()

    return auth_url, state_token


def verify_oauth_state(state: str) -> tuple[uuid.UUID, str]:
    """Validate OAuth callback state JWT and extract (user_id, nonce)."""
    settings = get_settings()
    try:
        payload = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise OAuthStateError("OAuth session expired. Please try connecting Google again.") from exc
    except jwt.PyJWTError as exc:
        raise OAuthStateError("Invalid OAuth state parameter.") from exc

    if payload.get("purpose") != "google_oauth":
        raise OAuthStateError("Invalid OAuth state purpose.")

    nonce = str(payload.get("nonce") or "").strip()
    sub = str(payload.get("sub") or "").strip()
    if not nonce or not sub:
        raise OAuthStateError("Incomplete OAuth state payload.")
    try:
        return uuid.UUID(sub), nonce
    except ValueError as exc:
        raise OAuthStateError("Invalid OAuth user identifier.") from exc


async def exchange_google_code(
    db: AsyncSession,
    user_id: uuid.UUID,
    nonce: str,
    code: str,
) -> ConnectedIntegration:
    """Retrieve stored PKCE verifier, exchange authorization code, and persist encrypted tokens."""
    config = _client_config()
    now = datetime.now(timezone.utc)

    sess_q = await db.execute(
        select(OAuthSession).where(
            OAuthSession.nonce == nonce,
            OAuthSession.user_id == user_id,
            OAuthSession.provider == "google",
        )
    )
    oauth_session = sess_q.scalar_one_or_none()
    if not oauth_session:
        raise OAuthSessionError("Missing OAuth session or code verifier. Please restart Google sign-in.")
    if oauth_session.used_at is not None:
        raise OAuthSessionError("OAuth authorization session has already been used. Please reconnect.")

    expires_at = oauth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise OAuthSessionError("OAuth authorization session expired. Please try connecting again.")

    try:
        code_verifier = decrypt_secret(oauth_session.code_verifier_encrypted)
    except ValueError as exc:
        raise OAuthSessionError("Stored code verifier could not be decrypted. Please reconnect.") from exc

    if not code_verifier:
        raise OAuthSessionError("Missing code verifier in OAuth session. Please restart Google sign-in.")

    # Mark single-use session consumed before making the external token exchange request
    oauth_session.used_at = now
    await db.commit()

    flow = Flow.from_client_config(
        config,
        scopes=GOOGLE_SCOPES,
        redirect_uri=oauth_session.redirect_uri,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )

    try:
        await asyncio.to_thread(flow.fetch_token, code=code)
        creds = flow.credentials
    except Exception as exc:
        logger.warning("Google OAuth token exchange failed (%s).", type(exc).__name__)
        raise OAuthExchangeError(f"Google OAuth token exchange failed: {exc}") from exc

    # Fetch Google user profile email for display
    account_email: Optional[str] = None
    display_name: Optional[str] = "Google Account"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {creds.token}"},
        )
        if resp.status_code == 200:
            info = resp.json()
            account_email = info.get("email")
            display_name = info.get("name") or account_email or "Google Account"

    existing_q = await db.execute(
        select(ConnectedIntegration).where(
            ConnectedIntegration.user_id == user_id,
            ConnectedIntegration.provider == "google",
        )
    )
    integration = existing_q.scalar_one_or_none()
    if not integration:
        integration = ConnectedIntegration(
            user_id=user_id,
            provider="google",
        )
        db.add(integration)
        await db.flush()

    granted_scopes = list(creds.scopes or GOOGLE_SCOPES)
    integration.account_email = account_email
    integration.display_name = display_name
    integration.status = "connected"
    integration.scopes = granted_scopes
    integration.last_synced_at = datetime.now(timezone.utc)

    cred_q = await db.execute(
        select(OAuthCredential).where(OAuthCredential.integration_id == integration.id)
    )
    oauth_row = cred_q.scalar_one_or_none()
    cred_expiry = (
        creds.expiry.replace(tzinfo=timezone.utc)
        if creds.expiry and creds.expiry.tzinfo is None
        else creds.expiry
    )

    if not oauth_row:
        oauth_row = OAuthCredential(
            integration_id=integration.id,
            user_id=user_id,
            provider="google",
            access_token_encrypted=encrypt_secret(creds.token),
            refresh_token_encrypted=encrypt_secret(creds.refresh_token) if creds.refresh_token else None,
            scopes=granted_scopes,
            expires_at=cred_expiry,
        )
        db.add(oauth_row)
    else:
        oauth_row.access_token_encrypted = encrypt_secret(creds.token)
        if creds.refresh_token:
            oauth_row.refresh_token_encrypted = encrypt_secret(creds.refresh_token)
        oauth_row.scopes = granted_scopes
        oauth_row.expires_at = cred_expiry

    await db.commit()
    await db.refresh(integration)
    return integration


async def get_google_credentials(db: AsyncSession, user_id: uuid.UUID) -> Credentials:
    """Load, decrypt, and auto-refresh Google OAuth credentials for an authorized user."""
    settings = get_settings()
    if not settings.is_google_configured:
        raise IntegrationNotConfiguredError(
            "Google OAuth credentials (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET) are not configured in backend/.env."
        )

    q = await db.execute(
        select(ConnectedIntegration, OAuthCredential)
        .join(OAuthCredential, OAuthCredential.integration_id == ConnectedIntegration.id)
        .where(
            ConnectedIntegration.user_id == user_id,
            ConnectedIntegration.provider == "google",
            ConnectedIntegration.status == "connected",
        )
    )
    row = q.first()
    if not row:
        raise IntegrationNotConfiguredError(
            "Google account is not connected yet. Go to Integrations -> Connect Google Account to authorize Gmail and Calendar."
        )

    integration, oauth_row = row
    access_token = decrypt_secret(oauth_row.access_token_encrypted)
    refresh_token = decrypt_secret(oauth_row.refresh_token_encrypted) if oauth_row.refresh_token_encrypted else None

    creds = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.google_client_id.strip(),
        client_secret=settings.google_client_secret.strip(),
        scopes=oauth_row.scopes or GOOGLE_SCOPES,
    )
    if oauth_row.expires_at:
        creds.expiry = oauth_row.expires_at.replace(tzinfo=None)

    needs_refresh = bool(
        oauth_row.expires_at
        and oauth_row.expires_at <= datetime.now(timezone.utc) + timedelta(minutes=2)
    )
    if needs_refresh:
        if not refresh_token:
            integration.status = "error"
            await db.commit()
            raise IntegrationNotConfiguredError(
                "Google access token expired and no refresh token is stored. Please reconnect your Google account."
            )
        await asyncio.to_thread(creds.refresh, GoogleAuthRequest())
        oauth_row.access_token_encrypted = encrypt_secret(creds.token)
        if creds.expiry:
            oauth_row.expires_at = creds.expiry.replace(tzinfo=timezone.utc)
        integration.last_synced_at = datetime.now(timezone.utc)
        await db.commit()

    return creds
