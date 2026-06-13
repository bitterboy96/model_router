"""Runtime configuration loaded from environment / .env."""
from __future__ import annotations

import shutil
import shlex
from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

from .codex_models import discover_models


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RELAY_", env_file=".env", extra="ignore"
    )

    admin_key: str = "change-me-admin-key"
    db_path: str = "./model_router.db"

    backend: str = "auto"  # auto | codex | mock
    codex_bin: str = "codex"
    default_model: str = "gpt-5.5"
    # Advertised models. "auto" discovers every model the codex account can use
    # (from ~/.codex/models_cache.json); or give a comma-separated list. An
    # optional `-low`/`-high`/`-xhigh` suffix on any id selects codex's reasoning
    # effort for that model (see CodexBackend._resolve_model).
    models: str = "auto"
    codex_extra_args: str = "--sandbox read-only --skip-git-repo-check"
    request_timeout: int = 600
    codex_cwd: str = "./codex_workdir"

    host: str = "0.0.0.0"
    port: int = 8000

    @property
    def model_list(self) -> List[str]:
        if self.models.strip().lower() == "auto":
            models = discover_models()
        else:
            models = [m.strip() for m in self.models.split(",") if m.strip()]
        # Guarantee the default is always advertised so requests never 404.
        if self.default_model and self.default_model not in models:
            models = [self.default_model, *models]
        return models

    @property
    def extra_args(self) -> List[str]:
        return shlex.split(self.codex_extra_args)

    def resolve_backend(self) -> str:
        """Return the concrete backend ('codex' or 'mock')."""
        if self.backend == "codex":
            return "codex"
        if self.backend == "mock":
            return "mock"
        # auto-detect
        return "codex" if shutil.which(self.codex_bin) else "mock"


@lru_cache
def get_settings() -> Settings:
    return Settings()
