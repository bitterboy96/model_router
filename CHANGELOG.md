# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/).

## [0.1.0] - 2026-06-13

### Added
- OpenAI-compatible endpoints: `POST /v1/chat/completions` (streaming + non-streaming) and `GET /v1/models`.
- `codex exec` backend with JSONL parsing (assistant text, session id, token usage) and a deterministic mock backend fallback.
- Long multi-turn conversations via `conversation_id` mapped to codex `resume` sessions.
- Token auth with per-token quotas, request logging, and usage statistics (SQLite).
- ChatGPT-style single-file web console: token management, logs, stats, and a streaming Playground with light/dark themes.
- Automatic model discovery from `~/.codex/models_cache.json` (`RELAY_MODELS=auto`) so the router exposes every model the codex account can use.
- Reasoning-effort selection via `-low`/`-high`/`-xhigh` model-id suffixes, mapped to `-c model_reasoning_effort=`.
- SSE chunked replay so non-streaming codex output is delivered as a smooth progressive stream.
- Packaging (`pyproject.toml`), MIT license, and CI across Python 3.9–3.12.
