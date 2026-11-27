from __future__ import annotations

import os
import uuid
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Every value is read from the environment."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash"
    redis_url: str = "redis://127.0.0.1:6379/0"
    dash_cache_ttl_seconds: int = 600
    auth_mode: str = "stub"
    app_env: str = "local"
    default_org_id: uuid.UUID = uuid.UUID("11111111-1111-1111-1111-111111111111")

    @property
    def stub_auth_enabled(self) -> bool:
        return self.auth_mode == "stub"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()


os.environ.setdefault("APP_ENV", os.environ.get("APP_ENV", "local"))
