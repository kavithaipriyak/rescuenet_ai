"""
auth/security.py
================
OAuth2 password-bearer scheme and the central AuthService that handles
registration, login, and token refresh.

Uses Member 1 schema fields:
  - User.full_name  (not User.name)
  - User.hashed_password  (not User.password_hash)
"""
from __future__ import annotations

import logging

from fastapi.security import OAuth2PasswordBearer

from backend.auth.jwt import TokenError, create_access_token, create_refresh_token, decode_token
from backend.auth.password import hash_password, verify_password
from backend.models.member1_models import User, UserRole
from backend.repositories.user_repository import UserRepository

logger = logging.getLogger("rescuenet.auth.security")

# OAuth2 scheme – reads the token from Authorization: Bearer <token>
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


class AuthError(Exception):
    """Raised by AuthService for business-logic auth failures."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthService:
    """
    Central authentication service.

    Args:
        user_repo: UserRepository for database access.
    """

    def __init__(self, user_repo: UserRepository) -> None:
        self._repo = user_repo

    async def register(
        self,
        *,
        name: str,
        email: str,
        password: str,
        role: UserRole = UserRole.DONOR,
    ) -> User:
        """
        Register a new user account.

        Args:
            name:     Display name (stored as full_name).
            email:    Unique email address.
            password: Plaintext password (hashed before storage).
            role:     UserRole assigned to this account.

        Returns:
            Newly created and flushed User instance.

        Raises:
            AuthError: When the email is already registered.
        """
        email = email.lower().strip()
        if await self._repo.email_exists(email):
            raise AuthError(f"Email already registered: {email}", status_code=409)

        user = User(
            full_name=name.strip(),
            email=email,
            hashed_password=hash_password(password),
            role=role,
            is_active=True,
        )
        await self._repo.add(user)
        logger.info("User registered | email=%s role=%s", email, role.value)
        return user

    async def authenticate(self, *, email: str, password: str) -> User:
        """
        Verify credentials and return the authenticated User.

        Args:
            email:    User email.
            password: Plaintext password.

        Returns:
            Authenticated User instance.

        Raises:
            AuthError: On invalid credentials or inactive account.
        """
        user = await self._repo.get_by_email(email.lower().strip())
        if not user or not verify_password(password, user.hashed_password):
            raise AuthError("Invalid email or password", status_code=401)
        if not user.is_active:
            raise AuthError("Account is deactivated", status_code=403)
        logger.info("User authenticated | user_id=%s", user.id)
        return user

    def issue_tokens(self, user: User) -> dict[str, str]:
        """
        Issue access + refresh token pair for an authenticated user.

        Args:
            user: Authenticated User instance.

        Returns:
            Dict with 'access_token', 'refresh_token', and 'token_type'.
        """
        access = create_access_token(
            user_id=user.id, email=user.email, role=user.role.value
        )
        refresh = create_refresh_token(user_id=user.id)
        return {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "bearer",
        }

    async def refresh(self, refresh_token: str) -> dict[str, str]:
        """
        Exchange a valid refresh token for a new access token.

        Args:
            refresh_token: JWT refresh token string.

        Returns:
            New token pair dict.

        Raises:
            AuthError: On invalid or expired refresh token.
        """
        try:
            payload = decode_token(refresh_token, expected_type="refresh")
        except TokenError as exc:
            raise AuthError(str(exc), status_code=401) from exc

        user = await self._repo.get_active(payload["sub"])
        if not user:
            raise AuthError("User not found or inactive", status_code=401)

        return self.issue_tokens(user)
