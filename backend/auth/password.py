"""
auth/password.py
================
Bcrypt password hashing and verification.

Uses the bcrypt library directly (avoids passlib 1.7 / bcrypt 4+ compatibility
issue where passlib tries to read bcrypt.__about__.__version__ which no longer
exists in bcrypt 4.x / 5.x).
"""
from __future__ import annotations

import bcrypt


def hash_password(plain: str) -> str:
    """
    Hash a plaintext password using bcrypt.

    Args:
        plain: The raw password string.

    Returns:
        bcrypt hash string safe for database storage.
    """
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """
    Verify a plaintext password against a stored bcrypt hash.

    Args:
        plain:  The candidate plaintext password.
        hashed: The stored hash from the database.

    Returns:
        True when *plain* matches *hashed*.
    """
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False
