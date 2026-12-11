"""Runtime settings, read from the environment (prefix ``HELMOS_``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HELMOS_", env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://helmos:helmos@localhost:5432/helmos"
    secret_key: str = Field(default="dev-only-change-me-0123456789abcdef", min_length=32)
    token_ttl_minutes: int = 60 * 12
    packs_dir: Path = REPO_ROOT / "packs"
    evals_dir: Path = REPO_ROOT / "evals"
    cors_origins: list[str] = ["http://localhost:3000"]

    # LLM gateway. Any OpenAI-compatible endpoint works (LiteLLM, Ollama, vLLM, hosted APIs).
    # With no base URL set, agents use the built-in deterministic planner, so the app,
    # the tests and the demo run fully offline.
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_timeout_s: float = 30.0
    # What a million tokens cost through that gateway, in rupees, for the Trust page.
    llm_inr_per_million_tokens: float = 60.0

    # Global agent kill switch: when true no agent action executes anywhere.
    agents_kill_switch: bool = False

    def assert_safe_for_production(self) -> None:
        if self.env == "prod" and self.secret_key.startswith("dev-only"):
            raise RuntimeError("HELMOS_SECRET_KEY must be set in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
