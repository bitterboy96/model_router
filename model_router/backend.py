"""Model backends. Real backend shells out to `codex exec`; mock is built-in.

Both expose the same async-generator contract via `run_turn(...)`, yielding
events:

    {"type": "delta", "text": "..."}            # incremental output
    {"type": "done",  "text": "<full>",
     "session_id": "...", "prompt_tokens": int,
     "completion_tokens": int}                  # exactly once, last

The relay treats `session_id` as the handle to resume a long conversation.
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import uuid
from typing import AsyncIterator, Dict, List, Optional

from .config import Settings

# Prepended to the first turn of a fresh session so codex behaves as a
# conversational assistant over the API rather than a repo-editing agent.
SYSTEM_PREAMBLE = (
    "You are a helpful assistant answering over an API. Respond directly to the "
    "conversation below with your reply as the assistant. Do not modify files."
)


class BackendError(RuntimeError):
    pass


def _approx_tokens(text: str) -> int:
    # Rough heuristic when the backend doesn't report usage (~4 chars/token).
    return max(1, len(text) // 4) if text else 0


def _find_key(obj, keys) -> Optional[object]:
    """Depth-first search for the first matching key in nested dict/list."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and v not in (None, ""):
                return v
        for v in obj.values():
            found = _find_key(v, keys)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_key(v, keys)
            if found is not None:
                return found
    return None


# --------------------------------------------------------------------------- #
# Real codex backend
# --------------------------------------------------------------------------- #
class CodexBackend:
    name = "codex"

    def __init__(self, settings: Settings):
        self.s = settings
        os.makedirs(self.s.codex_cwd, exist_ok=True)

    # Optional reasoning-effort suffix on a model id (e.g. "gpt-5.5-high") maps to
    # codex's --model + `-c model_reasoning_effort=`. A bare model id keeps codex's
    # configured default effort. None of the real model slugs end in these tokens.
    _EFFORTS = ("low", "medium", "high", "xhigh")

    def _resolve_model(self, model: str):
        """Map an advertised model id to (base_model, reasoning_effort|None)."""
        for eff in self._EFFORTS:
            suffix = "-" + eff
            if model.endswith(suffix) and len(model) > len(suffix):
                return model[: -len(suffix)], eff
        return model, None

    def _build_cmd(self, prompt: str, model: str, resume: Optional[str], out_file: str) -> List[str]:
        base_model, effort = self._resolve_model(model)
        cmd = [self.s.codex_bin, "exec", "--json", "-o", out_file, "--model", base_model]
        if effort:
            cmd += ["-c", f"model_reasoning_effort={effort}"]
        cmd += self.s.extra_args
        if resume:
            cmd += ["resume", resume, prompt]
        else:
            cmd += [prompt]
        return cmd

    @staticmethod
    def _extract_assistant(ev: dict):
        """Return (full_text|None, delta|None) for assistant output in an event."""
        item = ev.get("item") or {}
        if not isinstance(item, dict):
            item = {}
        itype = str(item.get("type", "")).lower()
        if any(t in itype for t in ("agent_message", "assistant", "message")):
            txt = item.get("text")
            if txt is None:
                txt = item.get("content")
            if isinstance(txt, list):
                txt = "".join(
                    p.get("text", "") for p in txt if isinstance(p, dict)
                )
            if isinstance(txt, str):
                return txt, None
        # delta-style events
        etype = str(ev.get("type", "")).lower()
        if "delta" in etype or "delta" in ev:
            d = ev.get("delta")
            if isinstance(d, dict):
                d = d.get("text") or d.get("content")
            if isinstance(d, str):
                return None, d
        return None, None

    async def run_turn(
        self, prompt: str, model: str, resume_session_id: Optional[str] = None
    ) -> AsyncIterator[Dict]:
        if not resume_session_id:
            prompt = f"{SYSTEM_PREAMBLE}\n\n{prompt}"

        fd, out_file = tempfile.mkstemp(prefix="codex_last_", suffix=".txt")
        os.close(fd)
        cmd = self._build_cmd(prompt, model, resume_session_id, out_file)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=self.s.codex_cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        session_id: Optional[str] = resume_session_id
        current_text = ""
        prompt_tokens = 0
        completion_tokens = 0
        stderr_buf: List[str] = []

        async def drain_stderr():
            assert proc.stderr is not None
            async for line in proc.stderr:
                stderr_buf.append(line.decode("utf-8", "replace"))

        stderr_task = asyncio.create_task(drain_stderr())

        try:
            assert proc.stdout is not None
            while True:
                try:
                    raw = await asyncio.wait_for(
                        proc.stdout.readline(), timeout=self.s.request_timeout
                    )
                except asyncio.TimeoutError:
                    proc.kill()
                    raise BackendError("codex exec timed out")
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(ev, dict):
                    continue

                if session_id is None:
                    sid = _find_key(ev, {"thread_id", "session_id", "conversation_id"})
                    if isinstance(sid, str):
                        session_id = sid

                usage = _find_key(ev, {"usage"})
                if isinstance(usage, dict):
                    it = _find_key(usage, {"input_tokens", "prompt_tokens"})
                    ot = _find_key(usage, {"output_tokens", "completion_tokens"})
                    if isinstance(it, int):
                        prompt_tokens = it
                    if isinstance(ot, int):
                        completion_tokens = ot

                full, delta = self._extract_assistant(ev)
                if full is not None and full != current_text:
                    # emit the newly-added suffix as a delta
                    if full.startswith(current_text):
                        new = full[len(current_text):]
                    else:
                        new = full
                    current_text = full
                    if new:
                        yield {"type": "delta", "text": new}
                elif delta:
                    current_text += delta
                    yield {"type": "delta", "text": delta}

            await proc.wait()
            await stderr_task
        finally:
            if proc.returncode is None:
                proc.kill()

        # Authoritative final message from -o, if richer than what we streamed.
        final_text = current_text
        try:
            with open(out_file, "r", encoding="utf-8") as fh:
                file_text = fh.read().strip()
            if file_text and len(file_text) > len(final_text):
                # emit the remainder we hadn't streamed
                remainder = file_text[len(final_text):] if file_text.startswith(final_text) else ""
                if remainder:
                    yield {"type": "delta", "text": remainder}
                final_text = file_text
        except OSError:
            pass
        finally:
            try:
                os.remove(out_file)
            except OSError:
                pass

        if proc.returncode not in (0, None) and not final_text:
            tail = "".join(stderr_buf)[-800:]
            raise BackendError(f"codex exec failed (exit {proc.returncode}): {tail}")

        if completion_tokens == 0:
            completion_tokens = _approx_tokens(final_text)
        if prompt_tokens == 0:
            prompt_tokens = _approx_tokens(prompt)

        yield {
            "type": "done",
            "text": final_text,
            "session_id": session_id,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        }


# --------------------------------------------------------------------------- #
# Mock backend (no codex required) — deterministic, used for tests / demos.
# --------------------------------------------------------------------------- #
class MockBackend:
    name = "mock"

    def __init__(self, settings: Settings):
        self.s = settings
        self._turns: Dict[str, int] = {}

    async def run_turn(
        self, prompt: str, model: str, resume_session_id: Optional[str] = None
    ) -> AsyncIterator[Dict]:
        session_id = resume_session_id or ("mock-" + uuid.uuid4().hex[:16])
        turn = self._turns.get(session_id, 0) + 1
        self._turns[session_id] = turn

        last_line = prompt.strip().splitlines()[-1] if prompt.strip() else ""
        reply = (
            f"[codex-mock | model={model} | session={session_id} | turn={turn}] "
            f"You said: {last_line}"
        )

        for word in reply.split(" "):
            await asyncio.sleep(0)  # cooperative; keeps streaming semantics
            yield {"type": "delta", "text": word + " "}

        yield {
            "type": "done",
            "text": reply,
            "session_id": session_id,
            "prompt_tokens": _approx_tokens(prompt),
            "completion_tokens": _approx_tokens(reply),
        }


def make_backend(settings: Settings):
    resolved = settings.resolve_backend()
    if resolved == "codex":
        return CodexBackend(settings)
    return MockBackend(settings)
