"""Runtime settings. Every key is optional: missing keys switch features to demo/fallback mode."""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
DEFAULT_SECRET = "dev-only-change-me"  # noqa: S105  # nosec B105
FROZEN = bool(getattr(sys, "frozen", False))  # running from a PyInstaller EXE


def data_dir() -> Path:
    """Where the database and .env live. A packaged EXE must not write next to its own (temporary) files."""
    if os.environ.get("HARVIONYX_HOME"):
        return Path(os.environ["HARVIONYX_HOME"])
    if FROZEN:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Harvionyx Marketing Assistant"
    return BACKEND_DIR / "data"


DATA_DIR = data_dir()


def env_files(frozen: bool | None = None) -> tuple[Path, ...]:
    """.env files read at startup; later files win. The packaged EXE reads only the data-folder .env:
    its own code sits in a temporary folder under %TEMP%, so a stray .env there must never apply."""
    if FROZEN if frozen is None else frozen:
        return (DATA_DIR / ".env",)
    return (REPO_DIR / ".env", BACKEND_DIR / ".env", DATA_DIR / ".env")


LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=env_files(), extra="ignore")

    app_env: str = "local"
    database_url: str = f"sqlite:///{(DATA_DIR / 'harvionyx.db').as_posix()}"
    web_dir: str = ""  # folder with the built frontend (frontend/out); served at / when set
    secret_key: str = DEFAULT_SECRET
    access_token_minutes: int = 60 * 24 * 7
    allow_signup: bool = False
    frontend_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    # Host names this server answers to (comma-separated, "*.example.com" allowed, "*" turns the check off).
    # Blank = automatic: the desktop app answers only to 127.0.0.1 / localhost; a server deployment
    # without a built UI skips the check. Set it on a server, e.g. ALLOWED_HOSTS=api.yourdomain.com.
    allowed_hosts: str = ""
    public_api_url: str = ""  # e.g. https://api.yourdomain.com (used in the tracking snippet)
    demo_mode: bool = False
    keys_editable: bool = True  # owner can enter API keys in Settings (saved to the data-folder .env)
    scheduler_enabled: bool = True
    log_level: str = "INFO"

    # LLM providers, tried in order. Unconfigured providers are skipped.
    llm_providers: str = "groq,gemini,openai,anthropic"
    groq_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-5-5"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2

    # Data connectors
    youtube_api_key: str | None = None
    meta_access_token: str | None = None
    instagram_business_account_id: str | None = None
    meta_graph_version: str = "v23.0"
    linkedin_access_token: str | None = None
    linkedin_org_id: str | None = None
    linkedin_version: str = "202510"
    tavily_api_key: str | None = None
    serper_api_key: str | None = None
    http_timeout_seconds: float = 20.0
    bot_contact_url: str = ""  # your website; sent in the User-Agent of public feed requests

    # Engine tuning
    embeddings_provider: str = "hashing"  # hashing | fastembed
    breakout_ratio: float = 2.0
    duplicate_similarity: float = 0.90
    past_performance_similarity: float = 0.55
    global_markets: str = "US,GB,CA,AU,IN,IE,NZ,SG,ZA,NG,PH"
    max_new_competitors_per_run: int = 10

    @field_validator("secret_key", mode="before")
    @classmethod
    def _blank_secret(cls, v: object) -> object:
        # `SECRET_KEY=` left blank in .env must not become an empty signing key.
        return DEFAULT_SECRET if v is None or (isinstance(v, str) and not v.strip()) else v

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.frontend_origins.split(",") if o.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        return [h.strip().lower().strip("[]") for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def provider_order(self) -> list[str]:
        return [p.strip().lower() for p in self.llm_providers.split(",") if p.strip()]

    @property
    def global_market_list(self) -> list[str]:
        return [c.strip().upper() for c in self.global_markets.split(",") if c.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
