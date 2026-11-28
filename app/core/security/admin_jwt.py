"""Admin-panel tokens.

Signed with ADMIN_JWT_SECRET_KEY (never JWT_SECRET_KEY), so app-user tokens and
admin tokens are cryptographically disjoint: neither decodes with the other's
key. The `type="admin"` claim is a second, belt-and-braces check.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt
from fastapi import HTTPException, status

from app.core.config.settings import settings

ADMIN_TOKEN_TYPE = "admin"


def _admin_secret() -> str:
    secret = settings.ADMIN_JWT_SECRET_KEY
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin panel is not configured (ADMIN_JWT_SECRET_KEY unset)",
        )
    if secret == settings.JWT_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_JWT_SECRET_KEY must differ from JWT_SECRET_KEY",
        )
    return secret


def create_admin_token(admin_id: str) -> tuple[str, int]:
    """Return (token, expires_in_seconds)."""
    now = datetime.now(timezone.utc)
    expires_in = settings.ADMIN_TOKEN_EXPIRE_MINUTES * 60
    payload = {
        "sub": admin_id,
        "type": ADMIN_TOKEN_TYPE,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    token = jwt.encode(payload, _admin_secret(), algorithm=settings.JWT_ALGORITHM)
    return token, expires_in


def decode_admin_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        payload = jwt.decode(
            token, _admin_secret(), algorithms=[settings.JWT_ALGORITHM]
        )
    except jwt.PyJWTError:
        return None
    if payload.get("type") != ADMIN_TOKEN_TYPE:
        return None
    return payload
