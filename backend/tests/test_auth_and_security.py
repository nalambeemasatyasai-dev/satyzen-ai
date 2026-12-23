"""Security, encryption, authentication, and multi-user ownership isolation tests."""
import pytest
from httpx import AsyncClient

from app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)


def test_password_hashing_and_verification() -> None:
    raw = "StrongPass!2026"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_secret_encryption_roundtrip() -> None:
    oauth_token = "ya29.a0AfH6SMBx_sensitive_google_token"
    encrypted = encrypt_secret(oauth_token)
    assert encrypted != oauth_token
    assert oauth_token not in encrypted
    assert decrypt_secret(encrypted) == oauth_token


def test_jwt_create_and_decode() -> None:
    token = create_access_token("12345678-1234-5678-1234-567812345678")
    payload = decode_access_token(token)
    assert payload["sub"] == "12345678-1234-5678-1234-567812345678"
    assert payload["iss"] == "satyzen-ai"


@pytest.mark.asyncio
async def test_auth_lifecycle_and_ownership_isolation(client: AsyncClient) -> None:
    # Unauthenticated request must fail
    unauth = await client.get("/api/v1/workflows")
    assert unauth.status_code == 401

    # Register User A
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@satyzen.ai", "full_name": "Alice", "password": "Password123!"},
    )
    assert reg_a.status_code == 201
    token_a = reg_a.json()["access_token"]

    # Duplicate email rejected
    dup = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@satyzen.ai", "full_name": "Alice 2", "password": "Password123!"},
    )
    assert dup.status_code == 409

    # Register User B
    reg_b = await client.post(
        "/api/v1/auth/register",
        json={"email": "bob@satyzen.ai", "full_name": "Bob", "password": "Password123!"},
    )
    assert reg_b.status_code == 201
    token_b = reg_b.json()["access_token"]

    # User A creates a conversation & a task
    conv = await client.post(
        "/api/v1/chat/conversations",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"title": "Alice Private Chat"},
    )
    assert conv.status_code == 201
    conv_id = conv.json()["id"]

    # User B cannot read or delete User A's conversation
    b_read = await client.get(
        f"/api/v1/chat/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert b_read.status_code == 404
    b_del = await client.delete(
        f"/api/v1/chat/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert b_del.status_code == 404
