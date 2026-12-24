"""Application configuration loaded from backend/.env using Pydantic Settings."""

import os
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Canonical backend directory and environment configuration file.
# The backend/.env file is the configuration file loaded by the backend service.
BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
CANONICAL_ENV_FILE = BACKEND_DIR / ".env"

DEFAULT_DEV_SECRET = "development-insecure-secret-key-32-bytes-minimum-length!"

# When set to "1", backend/.env is not read (the test suite sets this so a developer's local
# production-like .env can never change test behaviour or leak real API keys into tests).
IGNORE_ENV_FILE_VAR = "ORVIAN_IGNORE_ENV_FILE"

KNOWN_LLM_PROVIDERS = ("anthropic", "gemini", "groq", "openai")


def escape_alembic_url(url: str) -> str:
    """Escape percent signs in database URLs for Python ConfigParser interpolation."""
    return url.replace("%", "%%")


def validate_neon_ssl_mode(url: str, field_name: str, is_direct: bool = False) -> str:
    """Validate that database URLs enforce sslmode=require and reject invalid configurations."""
    # Normalize protocol first
    normalized_url = url
    if normalized_url.startswith("postgres://"):
        normalized_url = normalized_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif normalized_url.startswith("postgresql://") and not normalized_url.startswith(
        "postgresql+"
    ):
        normalized_url = normalized_url.replace("postgresql://", "postgresql+psycopg://", 1)

    parsed = urlparse(normalized_url)
    hostname = (parsed.hostname or "").lower()
    query = parse_qs(parsed.query, keep_blank_values=True)

    # 1. Reject duplicate or conflicting sslmode parameters
    sslmode_list = query.get("sslmode", [])
    if len(sslmode_list) > 1:
        raise ValueError(f"{field_name} contains duplicate 'sslmode' parameters: {sslmode_list}.")

    sslmode = sslmode_list[0].lower() if sslmode_list else ""
    is_local = hostname in ("localhost", "127.0.0.1", "")
    is_neon = "neon.tech" in hostname

    # 2. Enforce sslmode=require for Neon and remote databases
    if (is_neon or not is_local) and sslmode != "require":
        raise ValueError(
            f"{field_name} must enforce 'sslmode=require' for Neon and remote databases. "
            f"Received sslmode='{sslmode or 'none'}' for host '{hostname}'."
        )

    # 3. Reject pooled Neon connections for DIRECT_DATABASE_URL
    if is_direct and is_neon and "-pooler" in hostname:
        raise ValueError(
            f"{field_name} cannot use a pooled Neon connection ('{hostname}'). "
            "A direct (unpooled) connection string is required for schema migrations."
        )

    return normalized_url


class Settings(BaseSettings):
    """Orvian application settings."""

    model_config = SettingsConfigDict(
        # The backend/.env file is the canonical environment file.
        # Disabled when ORVIAN_IGNORE_ENV_FILE=1 (evaluated at import; the test suite sets it).
        env_file=None if os.environ.get(IGNORE_ENV_FILE_VAR) == "1" else str(CANONICAL_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    PROJECT_NAME: str = "Orvian"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    DEBUG: bool = False
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Database (Neon PostgreSQL with pgvector)
    DATABASE_URL: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/orvian",
        description="Runtime database connection string (Neon pooled endpoint).",
    )
    DIRECT_DATABASE_URL: str | None = Field(
        default=None,
        description="Direct unpooled database connection string required for Alembic migrations.",
    )
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_PRE_PING: bool = True
    DB_POOL_TIMEOUT: int = 30
    # Replace pooled connections older than this. Below Neon's 5-minute idle suspend, so a
    # request never waits on a connection the suspended compute has silently dropped.
    DB_POOL_RECYCLE_SECONDS: int = Field(default=240, ge=30)
    # Give up on a new connection after this long instead of the OS default (~20 s).
    DB_CONNECT_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)

    # Rate-limit counters. "memory://" is per process: fine for one server (Render), not for
    # serverless instances (Vercel), which need a shared store such as Upstash Redis
    # ("rediss://default:<token>@<host>:6379").
    RATE_LIMIT_STORAGE_URI: str = "memory://"
    # Header holding the real client IP, set (not just passed through) by the platform's edge,
    # e.g. "x-real-ip" on Vercel. Unset: the connecting address, which behind a proxy is the
    # proxy's. Only set this when the platform overwrites the header, or clients can spoof it.
    CLIENT_IP_HEADER: str | None = None

    # Authentication & Session Security
    AUTH_SECRET_KEY: str = Field(
        default=DEFAULT_DEV_SECRET,
        description="Secret key for signing sessions and tokens.",
    )
    AUTH_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    EMAIL_VERIFICATION_TOKEN_EXPIRE_HOURS: int = 24
    EMAIL_VERIFICATION_OTP_EXPIRE_MINUTES: int = 15
    MAX_OTP_ATTEMPTS: int = 5
    RESEND_COOLDOWN_SECONDS: int = 60
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 15

    # Session & CSRF Cookies
    SESSION_COOKIE_NAME: str = "orvian_session"
    SESSION_COOKIE_SECURE: bool = False
    SESSION_COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    CSRF_COOKIE_NAME: str = "orvian_csrf"

    # One-click shared demo login (read-only synthetic data). Off unless enabled.
    DEMO_LOGIN_ENABLED: bool = False
    DEMO_USER_EMAIL: str = "demo-visitor@orvian.local"
    DEMO_SESSION_HOURS: int = Field(default=2, ge=1, le=24)
    DEMO_LOGIN_RATE_LIMIT: str = "5/minute"
    # Freezes "today" for demo accounts so the seeded snapshot never goes stale (overdue
    # ages, "this month"). Unset: the real UTC date. Seed with the same date (the seed
    # script defaults its anchor to this value).
    DEMO_AS_OF_DATE: date | None = None

    # Google OAuth
    GOOGLE_OAUTH_CLIENT_ID: str | None = None
    GOOGLE_OAUTH_CLIENT_SECRET: str | None = None
    GOOGLE_OAUTH_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/google/callback"

    # SMTP & Resend Email Configuration
    RESEND_API_KEY: str | None = None
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_TIMEOUT_SECONDS: float = 10.0
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str = "noreply@orvian.local"
    SMTP_FROM_NAME: str = "Orvian Assistant"

    # AI Configuration
    # Chat providers are tried in LLM_PROVIDERS order (comma-separated, subset of
    # anthropic,gemini,groq,openai). A provider whose API key is missing is skipped.
    LLM_PROVIDERS: str = "anthropic,gemini,groq,openai"
    # Anthropic (Claude) is the primary provider when its key is set; billed per token.
    ANTHROPIC_API_KEY: str | None = None
    ANTHROPIC_MODEL: str = "claude-opus-5-6"
    # Claude always thinks before answering; effort sets how much (and how many tokens).
    ANTHROPIC_EFFORT: Literal["low", "medium", "high"] = "medium"
    # Claude's output cap. Higher than LLM_MAX_OUTPUT_TOKENS because thinking counts toward
    # it; it is a ceiling, not a charge.
    ANTHROPIC_MAX_OUTPUT_TOKENS: int = Field(default=8000, ge=1024, le=32000)
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GROQ_API_KEY: str | None = None
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    OPENAI_API_KEY: str | None = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    # Which orchestrator answers /chat: "graph" (LangGraph port) or "loop" (original loop).
    ORCHESTRATOR: Literal["graph", "loop"] = "graph"
    # Exactly one embedding model is used for search; it never falls back. "deterministic"
    # is an offline hashing embedder for tests and zero-cost evals only.
    EMBEDDING_PROVIDER: Literal["openai", "deterministic"] = "openai"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIMENSIONS: int = Field(default=1536, ge=256, le=3072)
    RAG_TOP_K: int = Field(default=5, ge=1, le=8)
    RAG_MAX_COSINE_DISTANCE: float = Field(default=0.58, ge=0.05, le=1.5)
    LLM_TIMEOUT_SECONDS: int = 30
    # Per-provider SDK retries; kept low so the fallback chain moves on quickly.
    LLM_MAX_RETRIES: int = Field(default=1, ge=0, le=5)
    LLM_MAX_TOOL_ITERATIONS: int = Field(default=5, ge=1, le=8)
    LLM_MAX_TOOL_CALLS: int = Field(default=8, ge=1, le=20)
    LLM_MAX_OUTPUT_TOKENS: int = Field(default=800, ge=64, le=4000)
    LLM_MAX_INPUT_TOKENS_PER_REQUEST: int = Field(default=16000, ge=1000, le=64000)
    CHAT_RATE_LIMIT: str = "10/minute"

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def normalize_log_level(cls, v: object) -> object:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("LLM_PROVIDERS")
    @classmethod
    def validate_llm_providers(cls, v: str) -> str:
        names = [n.strip().lower() for n in v.split(",") if n.strip()]
        unknown = [n for n in names if n not in KNOWN_LLM_PROVIDERS]
        if unknown:
            raise ValueError(f"Unknown LLM provider(s): {', '.join(unknown)}")
        if len(set(names)) != len(names):
            raise ValueError("LLM_PROVIDERS must not repeat a provider.")
        return ",".join(names)

    @property
    def llm_provider_order(self) -> list[str]:
        return [n for n in self.LLM_PROVIDERS.split(",") if n]

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        return validate_neon_ssl_mode(v, "DATABASE_URL", is_direct=False)

    @field_validator("DIRECT_DATABASE_URL")
    @classmethod
    def validate_direct_database_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_neon_ssl_mode(v, "DIRECT_DATABASE_URL", is_direct=True)

    @field_validator("DEMO_AS_OF_DATE", mode="before")
    @classmethod
    def blank_demo_as_of_is_unset(cls, v: object) -> object:
        # "DEMO_AS_OF_DATE=" in an env file means "not set", not an invalid date.
        return None if isinstance(v, str) and not v.strip() else v

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Enforce strict production security: no default secrets, secure cookies, SMTP."""
        if "*" in self.CORS_ORIGINS:
            # Credentials are allowed, so a wildcard would let Starlette reflect any origin
            # that sends cookies, letting every website make authenticated requests.
            raise ValueError("CORS_ORIGINS must list explicit origins; '*' is not allowed.")
        if self.ENVIRONMENT == "production":
            if self.AUTH_SECRET_KEY == DEFAULT_DEV_SECRET or len(self.AUTH_SECRET_KEY) < 32:
                raise ValueError(
                    "Production requires a custom AUTH_SECRET_KEY with at least 32 characters."
                )
            if not self.SESSION_COOKIE_SECURE:
                # Force secure cookies in production
                object.__setattr__(self, "SESSION_COOKIE_SECURE", True)
        return self

    @property
    def migration_database_url(self) -> str:
        """Return DIRECT_DATABASE_URL for Alembic migrations.

        Neon pooled connections (PgBouncer transaction mode) do not support DDL operations
        and locks required by Alembic. A direct connection URL is strictly required.
        """
        if not self.DIRECT_DATABASE_URL:
            raise ValueError(
                "DIRECT_DATABASE_URL is required for schema migrations. "
                "Never run migrations through a pooled connection."
            )
        return self.DIRECT_DATABASE_URL


def env_file_ignored() -> bool:
    """True when backend/.env must not be read (see ``IGNORE_ENV_FILE_VAR``)."""
    return os.environ.get(IGNORE_ENV_FILE_VAR) == "1"


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()
