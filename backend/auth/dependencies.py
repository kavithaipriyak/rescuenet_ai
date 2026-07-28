"""
auth/dependencies.py
====================
FastAPI dependencies for authentication and role-based access control.
Uses Member 1 schema from backend.models.member1_models.

Usage::

    @router.get("/me")
    async def me(current_user: CurrentUser) -> UserOut:
        return UserOut.model_validate(current_user)

    @router.post("/admin-only")
    async def admin(user: AdminUser) -> dict:
        ...
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth.jwt import TokenError, decode_token
from backend.auth.security import oauth2_scheme
from backend.database.session import get_db
from backend.models.member1_models import User, UserRole
from backend.repositories.user_repository import UserRepository

logger = logging.getLogger("rescuenet.auth.dependencies")


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """
    Decode the Bearer token and return the authenticated User.

    Args:
        token: JWT access token from the Authorization header.
        db:    Async database session.

    Returns:
        The authenticated, active User instance.

    Raises:
        HTTPException 401: On invalid / expired token or inactive user.
    """
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token, expected_type="access")
        user_id: str = payload.get("sub", "")
        if not user_id:
            raise credentials_exc
    except TokenError:
        raise credentials_exc

    repo = UserRepository(db)
    user = await repo.get_active(user_id)
    if user is None:
        logger.warning("Token valid but user not found or inactive | user_id=%s", user_id)
        raise credentials_exc

    return user


# Typed shortcut for clean route signatures
CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole):
    """
    Dependency factory that restricts a route to specific roles.

    Usage::

        @router.post("/admin")
        async def admin_endpoint(user: Annotated[User, Depends(require_roles(UserRole.ADMIN))]):
            ...
    """
    async def _check(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role {current_user.role.value!r} is not authorised for this endpoint",
            )
        return current_user
    return _check


# Pre-built role guards
DonorUser = Annotated[User, Depends(require_roles(UserRole.DONOR, UserRole.ADMIN))]
ReceiverUser = Annotated[User, Depends(require_roles(UserRole.RECEIVER, UserRole.ADMIN))]
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
