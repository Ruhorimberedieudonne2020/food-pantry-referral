"""Settings come from environment variables (or a .env file that is never
committed). Secrets such as the vLLM API key and database password live
only on the host."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    vllm_base_url: str
    vllm_api_key: str
    vllm_model: str
    vllm_timeout_seconds: float
    session_hours: int
    session_idle_minutes: int
    cookie_secure: bool


def load_settings() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL", "sqlite:///./pantry.db"),
        vllm_base_url=os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8000/v1"),
        vllm_api_key=os.getenv("VLLM_API_KEY", "not-set"),
        vllm_model=os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-0.5B-Instruct"),
        vllm_timeout_seconds=float(os.getenv("VLLM_TIMEOUT_SECONDS", "120")),
        session_hours=int(os.getenv("SESSION_HOURS", "8")),
        session_idle_minutes=int(os.getenv("SESSION_IDLE_MINUTES", "30")),
        cookie_secure=_bool(os.getenv("COOKIE_SECURE"), default=False),
    )


settings = load_settings()
