"""Tests for Google OAuth 2.0 PKCE flow: code_verifier preservation, validation, and failure modes."""
import base64
import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decrypt_secret
from app.models.integration import ConnectedIntegration, OAuthCredential, OAuthSession


def _fake_google_credentials() -> SimpleNamespace:
    return SimpleNamespace(
        token="fake-access-token-secret",
        refresh_token="fake-refresh-token-secret",
        scopes=["openid", "https://www.googleapis.com/auth/gmail.readonly"],
        expiry=datetime.now(timezone.utc) + timedelta(hours=1),
    )


@pytest.mark.asyncio
async def test_google_oauth_pkce_success_and_replay_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-value")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/integrations/google/callback")
    get_settings.cache_clear()

    try:
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": "oauth-ok@satyzen.ai", "full_name": "OAuth User", "password": "Password123!"},
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        user_id = uuid.UUID(reg.json()["user"]["id"])

        # 1. Start OAuth -> verify PKCE code_challenge and code_challenge_method=S256 in auth URL
        start_resp = await client.get("/api/v1/integrations/google/start", headers=headers)
        assert start_resp.status_code == 200
        auth_url = start_resp.json()["authorization_url"]
        state = start_resp.json()["state"]

        parsed = urlparse(auth_url)
        params = parse_qs(parsed.query)
        assert "code_challenge" in params
        assert params.get("code_challenge_method") == ["S256"]
        assert params.get("redirect_uri") == ["http://localhost:8000/api/v1/integrations/google/callback"]

        # Verify encrypted PKCE verifier was stored in DB and matches the URL code_challenge
        sess_row = (
            await db_session.execute(select(OAuthSession).where(OAuthSession.user_id == user_id))
        ).scalar_one()
        assert sess_row.used_at is None
        assert sess_row.redirect_uri == "http://localhost:8000/api/v1/integrations/google/callback"
        stored_verifier = decrypt_secret(sess_row.code_verifier_encrypted)
        assert sess_row.code_verifier_encrypted != stored_verifier
        expected_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(stored_verifier.encode("utf-8")).digest())
            .decode("utf-8")
            .rstrip("=")
        )
        assert params["code_challenge"][0] == expected_challenge

        # 2. Simulate Google callback with code + state -> verify exact verifier & redirect_uri passed
        captured_flow_kwargs: dict = {}
        captured_fetch_kwargs: dict = {}
        fake_creds = _fake_google_credentials()

        from google_auth_oauthlib.flow import Flow

        real_from_client_config = Flow.from_client_config

        def spy_from_client_config(client_config, scopes, **kwargs):
            captured_flow_kwargs.update(kwargs)
            flow_obj = real_from_client_config(client_config, scopes=scopes, **kwargs)

            def fake_fetch_token(**f_kwargs):
                captured_fetch_kwargs.update(f_kwargs)
                captured_fetch_kwargs["flow_code_verifier"] = flow_obj.code_verifier
                return {"access_token": fake_creds.token}

            flow_obj.fetch_token = fake_fetch_token  # type: ignore[method-assign]
            return flow_obj

        fake_userinfo = MagicMock()
        fake_userinfo.status_code = 200
        fake_userinfo.json.return_value = {"email": "google-user@gmail.com", "name": "Google User"}

        with (
            patch("app.services.integrations.google_oauth.Flow.from_client_config", side_effect=spy_from_client_config),
            patch("app.services.integrations.google_oauth.Flow.credentials", new_callable=lambda: property(lambda self: fake_creds)),
            patch("app.services.integrations.google_oauth.httpx.AsyncClient") as mock_http,
        ):
            mock_http.return_value.__aenter__.return_value.get = AsyncMock(return_value=fake_userinfo)
            cb_resp = await client.get(
                f"/api/v1/integrations/google/callback?code=auth_code_12345&state={state}",
                follow_redirects=False,
            )

        assert cb_resp.status_code == 307
        assert cb_resp.headers["location"].endswith("/integrations?google=connected")
        assert captured_flow_kwargs.get("code_verifier") == stored_verifier
        assert captured_flow_kwargs.get("redirect_uri") == "http://localhost:8000/api/v1/integrations/google/callback"
        assert captured_fetch_kwargs.get("flow_code_verifier") == stored_verifier
        assert captured_fetch_kwargs.get("code") == "auth_code_12345"

        # Verify integration & encrypted OAuth credentials persisted
        integ = (
            await db_session.execute(
                select(ConnectedIntegration).where(ConnectedIntegration.user_id == user_id)
            )
        ).scalar_one()
        assert integ.status == "connected"
        assert integ.account_email == "google-user@gmail.com"

        cred = (
            await db_session.execute(select(OAuthCredential).where(OAuthCredential.user_id == user_id))
        ).scalar_one()
        assert decrypt_secret(cred.access_token_encrypted) == "fake-access-token-secret"
        assert decrypt_secret(cred.refresh_token_encrypted) == "fake-refresh-token-secret"

        # 3. Replaying same callback state must be rejected (single-use PKCE session)
        replay_resp = await client.get(
            f"/api/v1/integrations/google/callback?code=auth_code_12345&state={state}",
            follow_redirects=False,
        )
        assert replay_resp.status_code == 307
        assert "google_error=" in replay_resp.headers["location"]

        # 4. Ensure sensitive values never appear in logs
        all_logs = caplog.text
        assert stored_verifier not in all_logs
        assert "auth_code_12345" not in all_logs
        assert "test-client-secret-value" not in all_logs
        assert "fake-access-token-secret" not in all_logs
        assert "fake-refresh-token-secret" not in all_logs
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_google_oauth_missing_verifier_invalid_state_expired_and_exchange_failure(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-value")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/integrations/google/callback")
    get_settings.cache_clear()

    try:
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": "oauth-err@satyzen.ai", "full_name": "OAuth Err", "password": "Password123!"},
        )
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        user_id = uuid.UUID(reg.json()["user"]["id"])
        settings = get_settings()

        # 1. Invalid state
        bad_state = await client.get(
            "/api/v1/integrations/google/callback?code=abc&state=tampered.jwt.token",
            follow_redirects=False,
        )
        assert bad_state.status_code == 307
        assert "Invalid%20OAuth%20state" in bad_state.headers["location"]

        # 2. Missing verifier (valid signed state whose OAuthSession does not exist in DB)
        orphan_state = jwt.encode(
            {
                "sub": str(user_id),
                "nonce": "nonexistent-nonce",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
                "purpose": "google_oauth",
            },
            settings.jwt_secret_key,
            algorithm=settings.jwt_algorithm,
        )
        missing_resp = await client.get(
            f"/api/v1/integrations/google/callback?code=abc&state={orphan_state}",
            follow_redirects=False,
        )
        assert missing_resp.status_code == 307
        assert "code%20verifier" in missing_resp.headers["location"].lower()

        # 3. Expired OAuth session (both expired state JWT and expired DB OAuthSession row)
        expired_jwt = jwt.encode(
            {
                "sub": str(user_id),
                "nonce": "expired-jwt-nonce",
                "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
                "purpose": "google_oauth",
            },
            settings.jwt_secret_key,
            algorithm=settings.jwt_algorithm,
        )
        exp_jwt_resp = await client.get(
            f"/api/v1/integrations/google/callback?code=abc&state={expired_jwt}",
            follow_redirects=False,
        )
        assert exp_jwt_resp.status_code == 307
        assert "expired" in exp_jwt_resp.headers["location"].lower()

        start_resp = await client.get("/api/v1/integrations/google/start", headers=headers)
        state_db_exp = start_resp.json()["state"]
        sess_exp = (
            await db_session.execute(select(OAuthSession).where(OAuthSession.user_id == user_id))
        ).scalar_one()
        sess_exp.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        await db_session.commit()

        exp_db_resp = await client.get(
            f"/api/v1/integrations/google/callback?code=abc&state={state_db_exp}",
            follow_redirects=False,
        )
        assert exp_db_resp.status_code == 307
        assert "expired" in exp_db_resp.headers["location"].lower()

        # 4. Token exchange failure from Google token endpoint
        start_resp_2 = await client.get("/api/v1/integrations/google/start", headers=headers)
        state_fail = start_resp_2.json()["state"]

        with patch(
            "app.services.integrations.google_oauth.Flow.fetch_token",
            side_effect=RuntimeError("(invalid_grant) Bad Request"),
        ):
            fail_resp = await client.get(
                f"/api/v1/integrations/google/callback?code=bad_code&state={state_fail}",
                follow_redirects=False,
            )

        assert fail_resp.status_code == 307
        assert "token%20exchange%20failed" in fail_resp.headers["location"].lower()

        # No ConnectedIntegration created on failure
        integ = (
            await db_session.execute(
                select(ConnectedIntegration).where(ConnectedIntegration.user_id == user_id)
            )
        ).scalar_one_or_none()
        assert integ is None
    finally:
        get_settings.cache_clear()
