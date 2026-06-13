"""OpenAI-compatible request/response schemas (subset we support)."""
from __future__ import annotations

from typing import Any, List, Literal, Optional, Union

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool", "developer"]
    # content may be a string or OpenAI's array-of-parts form.
    content: Union[str, List[Any], None] = None
    name: Optional[str] = None


class ChatCompletionRequest(BaseModel):
    model: Optional[str] = None
    messages: List[ChatMessage]
    stream: bool = False
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    # Relay extension: stable id that maps the chat to a persistent codex
    # session, enabling efficient long multi-turn conversations.
    conversation_id: Optional[str] = Field(default=None)


class TokenCreate(BaseModel):
    name: str = "token"
    quota: int = 0


class TokenToggle(BaseModel):
    enabled: bool
