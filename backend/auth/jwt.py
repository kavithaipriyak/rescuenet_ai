"""
auth/jwt.py
===========
JWT token creation and verification using python-jose.

Token payload (claims):
  sub   – user ID (str UUID)
  email – user email (for quick identity display)
  role  – UserRole value
  exp   – expiry timestamp (handled by jose)
  iat   – issued-at timestamp
  type  – 'access' | 'refresh'
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from jose import JWTError, jwt

from backend.config import get_settings

logger = logging.getLogger("rescuenet.auth.jwt")


class TokenError(Exception):
    """Raised when token creation or decoding fails."""


def _settings():
    return get_settings()


def create_access_token(
    *,
    user_id: str,
    email: str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    """
    Create a signed JWT access token.

    Args:
        user_id:       User UUID to embed as ``sub``.
        email:         User email address.
        role:          UserRole string value.
        expires_delta: Override the default access-token lifetime.

    Returns:
        Encoded JWT string.
    """
    s = _settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=s.jwt_access_expire_minutes))

    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": expire,
    }
    token = jwt.encode(payload, s.jwt_secret_key, algorithm=s.jwt_algorithm)
    logger.debug("Access token created | user_id=%s exp=%s", user_id, expire.isoformat())
    return token


def create_refresh_token(
    *,
    user_id: str,
    expires_delta: timedelta | None = None,
) -> str:
    """
    Create a signed JWT refresh token (minimal claims).

    Args:
        user_id:       User UUID to embed as ``sub``.
        expires_delta: Override the default refresh-token lifetime.

    Returns:
        Encoded JWT string.
    """
    s = _settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(days=s.jwt_refresh_expire_days))

    payload: dict[str, Any] = {
        "sub": user_id,
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": expire,
    }
    return jwt.encode(payload, s.jwt_secret_key, algorithm=s.jwt_algorithm)


def decode_token(token: str, expected_type: Literal["access", "refresh"] = "access") -> dict[str, Any]:
    """
    Decode and validate a JWT token.

    Args:
        token:         Raw JWT string from the Authorization header.
        expected_type: 'access' or 'refresh' — raises on type mismatch.

    Returns:
        Decoded payload dict with ``sub``, ``email``, ``role``, etc.

    Raises:
        TokenError: On expiry, invalid signature, or wrong token type.
    """
    s = _settings()
    try:
        payload = jwt.decode(token, s.jwt_secret_key, algorithms=[s.jwt_algorithm])
    except JWTError as exc:
        raise TokenError(f"Token invalid or expired: {exc}") from exc

    if payload.get("type") != expected_type:
        raise TokenError(
            f"Wrong token type: expected '{expected_type}', got '{payload.get('type')}'"
        )
    return payload
