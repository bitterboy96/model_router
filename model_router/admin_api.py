"""Admin API for the web console: token management, logs, stats."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from .db import Database
from .deps import get_backend, get_db, get_settings_dep, require_admin
from .schemas import TokenCreate, TokenToggle

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


@router.get("/info")
async def info(settings=Depends(get_settings_dep), backend=Depends(get_backend)):
    return {
        "backend": backend.name,
        "default_model": settings.default_model,
        "models": settings.model_list,
        "codex_bin": settings.codex_bin,
    }


@router.get("/stats")
async def stats(db: Database = Depends(get_db)):
    return await db.stats()


@router.get("/tokens")
async def list_tokens(db: Database = Depends(get_db)):
    return await db.list_tokens()


@router.post("/tokens")
async def create_token(body: TokenCreate, db: Database = Depends(get_db)):
    return await db.create_token(body.name, body.quota)


@router.patch("/tokens/{token_id}")
async def toggle_token(
    token_id: int, body: TokenToggle, db: Database = Depends(get_db)
):
    if not await db.get_token_by_id(token_id):
        raise HTTPException(status_code=404, detail="token not found")
    await db.set_token_enabled(token_id, body.enabled)
    return await db.get_token_by_id(token_id)


@router.delete("/tokens/{token_id}")
async def delete_token(token_id: int, db: Database = Depends(get_db)):
    if not await db.get_token_by_id(token_id):
        raise HTTPException(status_code=404, detail="token not found")
    await db.delete_token(token_id)
    return {"deleted": token_id}


@router.get("/logs")
async def logs(limit: int = 100, db: Database = Depends(get_db)):
    return await db.list_logs(min(max(limit, 1), 500))
