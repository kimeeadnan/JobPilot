"""Settings loaded from environment variables (and the .env file).

All config lives here so no other module reads os.environ directly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

# Providers with a working client. openai / anthropic / ollama come later.
SUPPORTED_PROVIDERS = ("gemini",)


PLACEHOLDER_KEY = "your-gemini-key-here"  # what .env.example ships with; same as "not set"


class ConfigError(Exception):
    """Raised when required settings are missing or invalid."""


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    gemini_api_key: str | None
    gemini_model: str
    llm_max_retries: int
    db_path: str
    database_url: str | None  # set = online version with accounts


@lru_cache
def get_settings() -> Settings:
    """Read settings once and cache them for the rest of the run."""
    load_dotenv()

    provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    if provider not in SUPPORTED_PROVIDERS:
        raise ConfigError(
            f"LLM_PROVIDER={provider!r} is not supported yet. Choose one of: {', '.join(SUPPORTED_PROVIDERS)}"
        )

    retries = os.getenv("LLM_MAX_RETRIES", "").strip() or "2"
    if not retries.isdigit():
        raise ConfigError(f"LLM_MAX_RETRIES={retries!r} must be a whole number, 0 or more.")

    key = os.getenv("GEMINI_API_KEY", "").strip()

    return Settings(
        llm_provider=provider,
        gemini_api_key=key if key and key != PLACEHOLDER_KEY else None,
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-2.5-flash",
        llm_max_retries=int(retries),
        db_path=os.getenv("JOBPILOT_DB", "").strip() or "data/jobpilot.db",
        database_url=os.getenv("DATABASE_URL", "").strip() or None,
    )
