"""Async SQLite persistence: API tokens, request logs, conversation->session map."""
from __future__ import annotations

import secrets
import time
from typing import Any, Dict, List, Optional

import aiosqlite

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    key         TEXT NOT NULL UNIQUE,
    enabled     INTEGER NOT NULL DEFAULT 1,
    quota       INTEGER NOT NULL DEFAULT 0,   -- 0 = unlimited (request count)
    used        INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS request_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    token_id      INTEGER,
    token_name    TEXT,
    model         TEXT,
    conversation  TEXT,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    status        TEXT,
    error         TEXT,
    latency_ms    INTEGER DEFAULT 0,
    created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    session_id      TEXT,
    model           TEXT,
    token_id        INTEGER,
    updated_at      REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(_SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._db is not None, "Database not connected"
        return self._db

    # ---- tokens ----
    async def create_token(self, name: str, quota: int = 0) -> Dict[str, Any]:
        key = "sk-relay-" + secrets.token_urlsafe(24)
        cur = await self.conn.execute(
            "INSERT INTO tokens(name, key, enabled, quota, used, created_at) "
            "VALUES (?,?,1,?,0,?)",
            (name, key, quota, time.time()),
        )
        await self.conn.commit()
        return await self.get_token_by_id(cur.lastrowid)  # type: ignore[arg-type]

    async def list_tokens(self) -> List[Dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT * FROM tokens ORDER BY id DESC"
        )
        return [dict(r) for r in await cur.fetchall()]

    async def get_token_by_id(self, token_id: int) -> Optional[Dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT * FROM tokens WHERE id=?", (token_id,)
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def get_token_by_key(self, key: str) -> Optional[Dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT * FROM tokens WHERE key=?", (key,)
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def set_token_enabled(self, token_id: int, enabled: bool) -> None:
        await self.conn.execute(
            "UPDATE tokens SET enabled=? WHERE id=?",
            (1 if enabled else 0, token_id),
        )
        await self.conn.commit()

    async def delete_token(self, token_id: int) -> None:
        await self.conn.execute("DELETE FROM tokens WHERE id=?", (token_id,))
        await self.conn.commit()

    async def increment_token_usage(self, token_id: int) -> None:
        await self.conn.execute(
            "UPDATE tokens SET used = used + 1 WHERE id=?", (token_id,)
        )
        await self.conn.commit()

    # ---- request logs ----
    async def add_log(self, **fields: Any) -> None:
        fields.setdefault("created_at", time.time())
        cols = ", ".join(fields.keys())
        placeholders = ", ".join("?" for _ in fields)
        await self.conn.execute(
            f"INSERT INTO request_logs({cols}) VALUES ({placeholders})",
            tuple(fields.values()),
        )
        await self.conn.commit()

    async def list_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT * FROM request_logs ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [dict(r) for r in await cur.fetchall()]

    async def stats(self) -> Dict[str, Any]:
        cur = await self.conn.execute(
            "SELECT COUNT(*) c, "
            "COALESCE(SUM(prompt_tokens),0) pt, "
            "COALESCE(SUM(completion_tokens),0) ct, "
            "COALESCE(SUM(CASE WHEN status='error' THEN 1 ELSE 0 END),0) errs "
            "FROM request_logs"
        )
        row = dict(await cur.fetchone())
        cur2 = await self.conn.execute("SELECT COUNT(*) c FROM tokens")
        row["tokens"] = dict(await cur2.fetchone())["c"]
        return {
            "requests": row["c"],
            "errors": row["errs"],
            "prompt_tokens": row["pt"],
            "completion_tokens": row["ct"],
            "tokens": row["tokens"],
        }

    # ---- conversations ----
    async def get_session(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT * FROM conversations WHERE conversation_id=?",
            (conversation_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def upsert_session(
        self, conversation_id: str, session_id: str, model: str, token_id: int
    ) -> None:
        await self.conn.execute(
            "INSERT INTO conversations(conversation_id, session_id, model, token_id, updated_at) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(conversation_id) DO UPDATE SET "
            "session_id=excluded.session_id, model=excluded.model, "
            "updated_at=excluded.updated_at",
            (conversation_id, session_id, model, token_id, time.time()),
        )
        await self.conn.commit()
