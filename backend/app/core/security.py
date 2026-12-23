"""Password hashing, JWT session tokens, and symmetric encryption for OAuth credentials."""
import base64
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

from app.core.config import get_settings

logger = logging.getLogger(__name__)
password_hasher = PasswordHash.recommended()


def hash_password(plain_password: str) -> str:
    """Hash a password using Argon2id."""
    return password_hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against an Argon2 hash."""
    try:
        return password_hasher.verify(plain_password, hashed_password)
    except Exception:
        return False


def create_access_token(subject: str, expires_delta: Optional[timedelta] = None) -> str:
    """Create a signed JWT access token for an authenticated user."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "iss": "satyzen-ai",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        issuer="satyzen-ai",
    )


def _get_fernet() -> Fernet:
    """Return a Fernet cipher derived from ENCRYPTION_KEY (or deterministic dev fallback)."""
    settings = get_settings()
    raw_key = settings.encryption_key.strip()
    if raw_key and not raw_key.startswith("CHANGE_ME"):
        try:
            return Fernet(raw_key.encode("utf-8"))
        except Exception as exc:
            logger.warning("Configured ENCRYPTION_KEY is not raw Fernet base64; deriving key via SHA-256: %s", exc)
            digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    if settings.app_env == "production":
        raise RuntimeError("ENCRYPTION_KEY must be configured in production.")

    # Development-only deterministic fallback derived from JWT secret so local restarts can decrypt tokens.
    digest = hashlib.sha256(f"satyzen-dev-enc:{settings.jwt_secret_key}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    """Encrypt sensitive tokens/secrets before persisting in PostgreSQL."""
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt stored tokens/secrets. Never return raw encrypted strings to clients."""
    if not ciphertext:
        return ""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored credential; verify ENCRYPTION_KEY.") from exc
