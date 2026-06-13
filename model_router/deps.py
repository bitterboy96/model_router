"""Shared dependencies: access to app state and auth checks."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException, Request, status

from .config import Settings
from .db import Database


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_backend(request: Request):
    return request.app.state.backend


def _bearer(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


async def require_token(
    authorization: Optional[str] = Header(default=None),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Authenticate an API request via a relay token (OpenAI-style Bearer)."""
    key = _bearer(authorization)
    if not key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"message": "Missing API key", "type": "auth"}},
        )
    token = await db.get_token_by_key(key)
    if not token or not token["enabled"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"message": "Invalid or disabled API key", "type": "auth"}},
        )
    if token["quota"] and token["used"] >= token["quota"]:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"error": {"message": "Token quota exceeded", "type": "quota"}},
        )
    return token


async def require_admin(
    request: Request,
    x_admin_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> bool:
    settings: Settings = request.app.state.settings
    provided = x_admin_key or _bearer(authorization)
    if not provided or provided != settings.admin_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin key",
        )
    return True
