"""Runtime settings, read from the environment (prefix ``HELMOS_``).

A few names come without the prefix because the hosting platform sets them: the database
URLs a Neon or Vercel Postgres integration adds (``DATABASE_URL_UNPOOLED``, ``DATABASE_URL``,
``POSTGRES_URL``), ``CRON_SECRET`` for scheduled calls, and ``VERCEL_PROJECT_PRODUCTION_URL``.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SECRET = "dev-only-change-me-0123456789abcdef"  # noqa: S105  (refused in production)
DEFAULT_DATABASE_URL = "postgresql+psycopg://helmos:helmos@localhost:5432/helmos"
# What a Neon integration on Vercel sets, best first: the unpooled URL keeps session state such
# as SET LOCAL ROLE on one server connection for the whole transaction.
DATABASE_URL_FALLBACKS = (
    "DATABASE_URL_UNPOOLED",
    "POSTGRES_URL_NON_POOLING",
    "DATABASE_URL",
    "POSTGRES_URL",
)
# The only database a Vercel preview may use. The platform's own variables are often shared by
# every environment, so on a preview they point at the live database (see ``on_preview``).
PREVIEW_DATABASE_URL = "HELMOS_PREVIEW_DATABASE_URL"
NO_DATABASE_URL = "postgresql+psycopg://preview:none@127.0.0.1:1/no-database"
PLACEHOLDER_WORDS = ("change-me", "changeme", "dev-only", "your-secret", "example", "placeholder")
ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def normalise_database_url(url: str) -> str:
    """``postgres://`` and ``postgresql://`` become the psycopg 3 driver URL; the query
    string (``sslmode`` and the like) is kept as it is."""
    url = url.strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def on_preview() -> bool:
    """A Vercel deployment that is not the live site: one per branch, built from code nobody
    has approved yet. Vercel sets VERCEL_ENV to ``production`` only for the live site."""
    if not os.environ.get("VERCEL"):
        return False
    env = os.environ.get("VERCEL_TARGET_ENV") or os.environ.get("VERCEL_ENV") or "production"
    return env != "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HELMOS_", env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = DEFAULT_DATABASE_URL
    secret_key: str = Field(default=DEFAULT_SECRET, min_length=32)
    # Keys that encrypt bank details and personal numbers in the database, newest first, comma
    # separated. Unset: a key derived from secret_key. See kernel/crypto.py.
    data_key: str | None = None
    token_ttl_minutes: int = 60 * 12
    packs_dir: Path = REPO_ROOT / "packs"
    evals_dir: Path = REPO_ROOT / "evals"
    cors_origins: list[str] = ["http://localhost:3000"]

    # Connection pool. Kept small: a serverless instance serves few requests at a time, and
    # a free Postgres plan allows few connections.
    db_pool_size: int = Field(default=2, ge=1, le=50)
    db_max_overflow: int = Field(default=8, ge=0, le=100)
    db_pool_recycle_s: int = Field(default=300, ge=30)
    # A role without BYPASSRLS that every session transaction switches to (SET LOCAL ROLE), for
    # hosts whose login role bypasses row-level security (Neon's owner role does). Unset: no switch.
    db_app_role: str | None = None
    # On the first request in a process: migrate, set up the app role and, in demo mode, seed
    # the demo company once. Safe under concurrent cold starts (Postgres advisory lock).
    auto_bootstrap: bool = False

    # Proxies whose X-Forwarded-For header is believed, comma separated: addresses, networks or host
    # names (the Lightsail setup names its Caddy container). Never "*": anyone could then pretend to
    # be any address, which defeats the limits on sign-in attempts.
    trusted_proxies: str = ""

    # Public sign-in options.
    demo_mode: bool = False  # "Try the demo" signs straight in as a demo user
    allow_signup: bool = False  # anyone may create a company
    public_url: str | None = None  # where the web app is served; default from Vercel, else localhost
    google_client_id: str | None = None
    google_client_secret: str | None = None
    resend_api_key: str | None = None  # password reset emails go through Resend when set
    mail_from: str = "Helmos <onboarding@resend.dev>"
    cron_secret: str | None = Field(default=None, validation_alias=AliasChoices("HELMOS_CRON_SECRET", "CRON_SECRET"))

    # Who hears about errors, failed jobs and failed backups: an email address (needs Resend) and/or
    # a webhook that takes {"text": ...}, such as Slack's.
    alert_email: str | None = None
    alert_webhook_url: str | None = None
    # The version of the code that is running, set by the Lightsail update script.
    commit: str = Field(default="", validation_alias=AliasChoices("HELMOS_COMMIT", "VERCEL_GIT_COMMIT_SHA"))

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

    @model_validator(mode="after")
    def _platform_defaults(self) -> Settings:
        if on_preview():
            # Whatever the environment says, a preview never opens the live database: its own
            # one when it has been given one, else an address that leads nowhere.
            own = os.environ.get(PREVIEW_DATABASE_URL, "").strip()
            self.database_url = own or NO_DATABASE_URL
        elif "database_url" not in self.model_fields_set:
            for name in DATABASE_URL_FALLBACKS:
                if os.environ.get(name):
                    self.database_url = os.environ[name]
                    break
        self.database_url = normalise_database_url(self.database_url)
        if not self.public_url:
            host = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
            self.public_url = f"https://{host}" if host else "http://localhost:3000"
        self.public_url = self.public_url.rstrip("/")
        if self.db_app_role is not None:
            self.db_app_role = self.db_app_role.strip() or None
        if self.db_app_role is not None and not ROLE_NAME.match(self.db_app_role):
            raise ValueError("HELMOS_DB_APP_ROLE must be a lowercase Postgres name (letters, digits, underscore)")
        if any(p == "*" or p.endswith("/0") for p in self.trusted_proxy_list):
            raise ValueError("HELMOS_TRUSTED_PROXIES must name the proxy; trusting every address is not allowed")
        for k in (
            "google_client_id",
            "google_client_secret",
            "resend_api_key",
            "cron_secret",
            "alert_email",
            "alert_webhook_url",
        ):
            if not (getattr(self, k) or "").strip():
                setattr(self, k, None)
        return self

    @property
    def trusted_proxy_list(self) -> list[str]:
        return [p.strip() for p in self.trusted_proxies.split(",") if p.strip()]

    @property
    def https(self) -> bool:
        return (self.public_url or "").startswith("https://")

    @property
    def data_keys(self) -> list[str]:
        return [k.strip() for k in (self.data_key or "").split(",") if k.strip()]

    @property
    def preview_without_database(self) -> bool:
        return self.database_url == NO_DATABASE_URL

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def deployed(self) -> bool:
        """Production, or any Vercel deployment (preview ones included)."""
        return self.env == "prod" or bool(os.environ.get("VERCEL"))

    @property
    def secret_is_default(self) -> bool:
        return self.secret_key == DEFAULT_SECRET or self.secret_key.startswith("dev-only")

    @property
    def secret_is_placeholder(self) -> bool:
        """The value from ``.env.example``, or another that anyone could guess."""
        k = self.secret_key.lower().replace("_", "-")
        return any(w in k for w in PLACEHOLDER_WORDS) or len(set(k)) < 10

    @property
    def signup_open(self) -> bool:
        """Sign-up creates a company, so on a deployed server it also needs HTTPS."""
        return self.allow_signup and (self.https or not self.deployed)

    def assert_safe_for_production(self) -> None:
        # With auto-bootstrap on, an unset key is generated once and kept in the database
        # (bootstrap.load_instance_secret), before any request is served.
        if self.deployed and self.secret_is_default and not self.auto_bootstrap:
            raise RuntimeError("HELMOS_SECRET_KEY must be set to a long random value in production")
        if self.deployed and not self.secret_is_default and self.secret_is_placeholder:
            raise RuntimeError(
                "HELMOS_SECRET_KEY is still the example value, so anyone could sign in as anyone. "
                "Set a random one, for example the output of: openssl rand -hex 32"
            )
        if self.deployed and not self.https and not self.demo_mode:
            raise RuntimeError(
                "a real company needs HTTPS: set HELMOS_PUBLIC_URL to the https:// address people open "
                "(only the demo, with made-up data, may run without it)"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
