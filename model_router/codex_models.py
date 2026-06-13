"""Discovery of codex models available to the logged-in account.

The codex CLI caches the account's model catalogue in
``~/.codex/models_cache.json``. When ``RELAY_MODELS=auto`` we read that file and
expose every listed (non-hidden) model, so the relay automatically tracks
whatever the account is entitled to. Discovery is best-effort: any failure falls
back to :data:`DEFAULT_MODELS`.
"""
from __future__ import annotations

import json
import os
from typing import List

# Known-good models for a ChatGPT-account codex login (used as a fallback and
# as the mock-backend catalogue). Verified working via `codex exec --model ...`.
DEFAULT_MODELS: List[str] = [
    "gpt-5.5",
    "gpt-5.4",
    "gpt-5.4-mini",
    "gpt-5.3-codex-spark",
]

# Reasoning-effort suffixes that may be appended to any model id (e.g.
# "gpt-5.5-high"); the backend maps them to `-c model_reasoning_effort=`.
REASONING_EFFORTS = ("low", "medium", "high", "xhigh")

_CACHE_PATH = os.path.expanduser("~/.codex/models_cache.json")


def discover_models(cache_path: str = _CACHE_PATH) -> List[str]:
    """Return model slugs the account can use, or DEFAULT_MODELS on any failure."""
    try:
        with open(cache_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        models = data.get("models")
        if not isinstance(models, list):
            return list(DEFAULT_MODELS)
        visible = [
            m for m in models
            if isinstance(m, dict) and m.get("visibility") == "list" and m.get("slug")
        ]
        # Stable order by 'priority' when present (lower = higher priority).
        visible.sort(key=lambda m: m.get("priority", 1_000_000))
        slugs = [m["slug"] for m in visible]
        return slugs or list(DEFAULT_MODELS)
    except (OSError, ValueError, KeyError):
        return list(DEFAULT_MODELS)
