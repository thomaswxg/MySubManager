from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List

from cryptography.fernet import Fernet
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"


def _load_or_create_dev_fernet_key() -> str:
    """Return a persisted dev Fernet key when running locally without an env var."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / ".dev_fernet.key"
    if key_file.exists():
        content = key_file.read_text(encoding="utf-8").strip()
        if content:
            return content
    generated = Fernet.generate_key().decode("utf-8")
    key_file.write_text(generated, encoding="utf-8")
    return generated


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "MySub Manager"
    app_env: str = "development"
    debug: bool = True
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = f"sqlite:///{(DATA_DIR / 'mysub.db').as_posix()}"

    subscription_encryption_key: str = ""
    jwt_secret_key: str = "mysub-dev-jwt-secret-change-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440

    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8000,http://localhost:8000"

    subscription_fetch_timeout: float = 15.0
    subscription_max_bytes: int = 10 * 1024 * 1024
    subscription_max_redirects: int = 3
    allow_private_subscription_urls: bool = False
    allow_http_subscription_urls: bool = True

    speedtest_max_concurrency: int = 10
    speedtest_timeout: float = 5.0
    speedtest_test_url: str = "https://www.gstatic.com/generate_204"
    singbox_binary_path: str = "sing-box"

    enable_scheduler: bool = True
    scheduler_poll_seconds: int = 60

    login_rate_limit_attempts: int = 10
    login_rate_limit_window_seconds: int = 300

    default_admin_username: str = "admin"
    default_admin_password: str = "ChangeMe123!"

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def resolve_encryption_key(self) -> str:
        key = (self.subscription_encryption_key or "").strip()
        if key and key != "replace-with-32-byte-url-safe-base64-fernet-key":
            return key
        if self.app_env.lower() in {"development", "dev", "test"}:
            return _load_or_create_dev_fernet_key()
        raise ValueError("SUBSCRIPTION_ENCRYPTION_KEY must be configured in production")


@lru_cache
def get_settings() -> Settings:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Settings()
