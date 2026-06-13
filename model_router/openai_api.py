"""OpenAI-compatible endpoints: /v1/models and /v1/chat/completions."""
from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .backend import BackendError
from .db import Database
from .deps import get_backend, get_db, get_settings_dep, require_token
from .prompt_utils import latest_user_text, render_transcript
from .schemas import ChatCompletionRequest

router = APIRouter()


@router.get("/v1/models")
async def list_models(
    settings=Depends(get_settings_dep), _token=Depends(require_token)
):
    now = int(time.time())
    return {
        "object": "list",
        "data": [
            {"id": m, "object": "model", "created": now, "owned_by": "codex-relay"}
            for m in settings.model_list
        ],
    }


async def _resolve_prompt(
    req: ChatCompletionRequest, db: Database
) -> Tuple[str, Optional[str], Optional[str]]:
    """Return (prompt, resume_session_id, conversation_id)."""
    conversation_id = req.conversation_id
    if conversation_id:
        existing = await db.get_session(conversation_id)
        if existing and existing.get("session_id"):
            # continue an existing codex session with only the new user turn
            return latest_user_text(req.messages), existing["session_id"], conversation_id
        # first turn of a tracked conversation -> send full transcript
        return render_transcript(req.messages), None, conversation_id
    # stateless: render everything, no persistence
    return render_transcript(req.messages), None, None


async def _finalize(
    db: Database,
    token: Dict[str, Any],
    model: str,
    conversation_id: Optional[str],
    done: Dict[str, Any],
    started: float,
    status: str = "ok",
    error: Optional[str] = None,
) -> None:
    sid = done.get("session_id")
    if conversation_id and sid:
        await db.upsert_session(conversation_id, sid, model, token["id"])
    await db.increment_token_usage(token["id"])
    await db.add_log(
        token_id=token["id"],
        token_name=token["name"],
        model=model,
        conversation=conversation_id,
        prompt_tokens=done.get("prompt_tokens", 0),
        completion_tokens=done.get("completion_tokens", 0),
        status=status,
        error=error,
        latency_ms=int((time.time() - started) * 1000),
    )


# codex exec only emits the assistant message once it is fully generated (no
# token-level stream). To honour the OpenAI streaming contract and give clients
# a smooth progressive reveal, we replay each delta as smaller sub-chunks paced
# over a short, length-independent window (~targeted number of chunks).
_REPLAY_TARGET_CHUNKS = 60
_REPLAY_DELAY = 0.012


def _subchunks(text: str):
    n = len(text)
    if n == 0:
        return
    size = max(1, math.ceil(n / _REPLAY_TARGET_CHUNKS))
    for i in range(0, n, size):
        yield text[i : i + size]


def _chunk(cid: str, model: str, created: int, delta: dict, finish=None) -> str:
    payload = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    body: ChatCompletionRequest,
    db: Database = Depends(get_db),
    backend=Depends(get_backend),
    settings=Depends(get_settings_dep),
    token: Dict[str, Any] = Depends(require_token),
):
    if not body.messages:
        raise HTTPException(status_code=400, detail="messages must not be empty")

    model = body.model or settings.default_model
    prompt, resume_sid, conversation_id = await _resolve_prompt(body, db)
    cid = "chatcmpl-" + uuid.uuid4().hex
    created = int(time.time())
    started = time.time()

    if body.stream:

        async def event_stream():
            done_event: Dict[str, Any] = {}
            try:
                # first chunk announces the assistant role
                yield _chunk(cid, model, created, {"role": "assistant"})
                async for ev in backend.run_turn(prompt, model, resume_sid):
                    if ev["type"] == "delta":
                        for piece in _subchunks(ev["text"]):
                            yield _chunk(cid, model, created, {"content": piece})
                            await asyncio.sleep(_REPLAY_DELAY)
                    elif ev["type"] == "done":
                        done_event = ev
                yield _chunk(cid, model, created, {}, finish="stop")
                yield "data: [DONE]\n\n"
                await _finalize(db, token, model, conversation_id, done_event, started)
            except BackendError as e:
                await _finalize(
                    db, token, model, conversation_id,
                    done_event or {}, started, status="error", error=str(e),
                )
                err = {"error": {"message": str(e), "type": "backend_error"}}
                yield f"data: {json.dumps(err, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # non-streaming
    text_parts = []
    done_event: Dict[str, Any] = {}
    try:
        async for ev in backend.run_turn(prompt, model, resume_sid):
            if ev["type"] == "delta":
                text_parts.append(ev["text"])
            elif ev["type"] == "done":
                done_event = ev
    except BackendError as e:
        await _finalize(
            db, token, model, conversation_id, {}, started,
            status="error", error=str(e),
        )
        return JSONResponse(
            status_code=502,
            content={"error": {"message": str(e), "type": "backend_error"}},
        )

    text = done_event.get("text") or "".join(text_parts)
    await _finalize(db, token, model, conversation_id, done_event, started)

    return {
        "id": cid,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": done_event.get("prompt_tokens", 0),
            "completion_tokens": done_event.get("completion_tokens", 0),
            "total_tokens": done_event.get("prompt_tokens", 0)
            + done_event.get("completion_tokens", 0),
        },
        # relay extension: surface the codex session powering this conversation
        "conversation_id": conversation_id,
        "session_id": done_event.get("session_id"),
    }
