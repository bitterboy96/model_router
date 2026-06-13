"""Helpers to turn OpenAI chat messages into a single codex prompt."""
from __future__ import annotations

from typing import Any, List

from .schemas import ChatMessage

ROLE_LABEL = {
    "system": "System",
    "developer": "System",
    "user": "User",
    "assistant": "Assistant",
    "tool": "Tool",
}


def content_to_text(content: Any) -> str:
    """Flatten OpenAI content (string or array-of-parts) to plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for p in content:
            if isinstance(p, dict):
                if isinstance(p.get("text"), str):
                    parts.append(p["text"])
                elif p.get("type") == "text" and isinstance(p.get("content"), str):
                    parts.append(p["content"])
            elif isinstance(p, str):
                parts.append(p)
        return "\n".join(parts)
    return str(content)


def latest_user_text(messages: List[ChatMessage]) -> str:
    for m in reversed(messages):
        if m.role == "user":
            return content_to_text(m.content)
    # fall back to last message of any role
    return content_to_text(messages[-1].content) if messages else ""


def render_transcript(messages: List[ChatMessage]) -> str:
    """Render the full transcript for a fresh codex session."""
    lines: List[str] = []
    for m in messages:
        label = ROLE_LABEL.get(m.role, m.role.capitalize())
        text = content_to_text(m.content).strip()
        if text:
            lines.append(f"[{label}]\n{text}")
    return "\n\n".join(lines)
