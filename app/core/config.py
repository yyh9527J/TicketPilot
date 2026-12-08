from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_JWT_SECRET = "dev-insecure-secret-change-me-32bytes-minimum"


class Settings(BaseSettings):
    """Runtime configuration, loaded from environment variables prefixed with ``TP_``."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_prefix="TP_",
        extra="ignore",
        case_sensitive=False,
    )

    # --- app -------------------------------------------------------------
    app_name: str = "TicketPilot"
    env: Literal["dev", "test", "prod"] = "dev"
    debug: bool = True
    log_level: str = "INFO"
    log_json: bool | None = None

    # --- database --------------------------------------------------------
    database_url: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'data' / 'ticketpilot.db').as_posix()}"
    db_echo: bool = False
    rls_enabled: bool = True

    # --- queue / cache ---------------------------------------------------
    redis_url: str | None = None
    queue_backend: Literal["auto", "memory", "redis"] = "auto"

    # --- auth ------------------------------------------------------------
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "ticketpilot"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 30 * 24 * 3600
    refresh_cookie_name: str = "tp_refresh"
    refresh_cookie_secure: bool = True
    invite_ttl_seconds: int = 7 * 24 * 3600
    invite_return_token: bool = True
    conversation_token_ttl_seconds: int = 2 * 3600
    conversation_token_secret: str = ""

    # --- llm -------------------------------------------------------------
    llm_provider: Literal["mock", "openai"] = "mock"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_timeout_seconds: float = 20.0
    llm_temperature: float = 0.2

    # --- embeddings ------------------------------------------------------
    embedding_provider: Literal["hashing", "openai"] = "hashing"
    embedding_dim: int = 1024
    embedding_base_url: str = "https://api.siliconflow.cn/v1"
    embedding_api_key: str = ""
    embedding_model: str = "BAAI/bge-m3"
    # OpenAI text-embedding-3 accepts ``dimensions``; bge-m3 and many
    # OpenAI-compatible gateways reject it. Off by default; output dimension is
    # still validated against ``embedding_dim``.
    embedding_send_dimensions: bool = False

    # --- http ------------------------------------------------------------
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    public_base_url: str = "http://localhost:8000"
    upload_dir: str = str(BASE_DIR / "data" / "uploads")
    max_upload_mb: int = 10

    # --- limits ----------------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_tenant_per_min: int = 60
    rate_limit_ip_per_min: int = 20
    # Account lockout is independent of the rate-limit toggle: repeated bad
    # passwords lock the account for ``login_lockout_seconds``.
    login_max_failures: int = 5
    login_lockout_seconds: int = 900
    idempotency_ttl_hours: int = 24
    llm_global_concurrency: int = 10
    llm_tenant_concurrency: int = 2
    quota_monthly_conversations: int = -1
    quota_monthly_tokens: int = -1
    quota_soft_degrade: bool = True

    # --- retrieval -------------------------------------------------------
    retrieval_top_k: int = 5
    retrieval_candidate_limit: int = 200
    # Minimum share of query terms that must appear in a chunk before it is
    # treated as evidence. Prevents the agent from answering unrelated
    # questions with the nearest (but irrelevant) FAQ block.
    retrieval_min_overlap: float = 0.2
    retrieval_vector_weight: float = 0.35
    chunk_target_tokens: int = 420
    chunk_overlap_tokens: int = 60
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    rrf_k: int = 60

    # --- agent / jobs ----------------------------------------------------
    agent_max_tool_calls: int = 3
    agent_timeout_seconds: float = 20.0
    job_max_attempts: int = 3
    job_retry_base_seconds: float = 1.0
    job_retry_max_seconds: float = 30.0

    # --- observability ---------------------------------------------------
    sentry_dsn: str = ""
    metrics_token: str = ""

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def effective_queue_backend(self) -> str:
        if self.queue_backend != "auto":
            return self.queue_backend
        return "redis" if self.redis_url else "memory"

    @property
    def json_logs(self) -> bool:
        if self.log_json is not None:
            return self.log_json
        return self.env == "prod"

    @model_validator(mode="before")
    @classmethod
    def _normalize_environment(cls, data: Any) -> Any:
        """Accept common environment spellings (production/prod/dev/...)."""
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        for key in ("env", "ENV", "TP_ENV"):
            if key not in normalized:
                continue
            value = str(normalized[key]).strip().lower()
            aliases = {
                "production": "prod",
                "prod": "prod",
                "development": "dev",
                "dev": "dev",
                "testing": "test",
                "test": "test",
                "local": "dev",
            }
            if value in aliases:
                normalized[key] = aliases[value]
            break
        return normalized

    @model_validator(mode="after")
    def _validate_production(self) -> Settings:
        if self.env == "prod":
            if self.jwt_secret == DEFAULT_JWT_SECRET:
                raise ValueError("TP_JWT_SECRET must be changed before running in production")
            if len(self.jwt_secret.encode("utf-8")) < 32:
                raise ValueError("TP_JWT_SECRET must be at least 32 bytes in production")
            if self.llm_provider == "openai" and not self.llm_api_key:
                raise ValueError("TP_LLM_API_KEY is required when TP_LLM_PROVIDER=openai")
            if self.embedding_provider == "openai" and not self.embedding_api_key:
                raise ValueError(
                    "TP_EMBEDDING_API_KEY is required when TP_EMBEDDING_PROVIDER=openai"
                )
            if "*" in self.cors_origins:
                raise ValueError("wildcard CORS origins are not allowed in production")
            if self.invite_return_token:
                # The response token is a development affordance; in prod the
                # invitation must be delivered out of band (email).
                self.invite_return_token = False
        if self.embedding_dim <= 0 or self.embedding_dim > 4096:
            raise ValueError("TP_EMBEDDING_DIM must be between 1 and 4096")
        if self.login_max_failures < 1:
            raise ValueError("TP_LOGIN_MAX_FAILURES must be at least 1")
        if self.login_lockout_seconds < 1:
            raise ValueError("TP_LOGIN_LOCKOUT_SECONDS must be at least 1")
        if self.idempotency_ttl_hours < 1:
            raise ValueError("TP_IDEMPOTENCY_TTL_HOURS must be at least 1")
        if not self.conversation_token_secret:
            self.conversation_token_secret = self.jwt_secret
        return self

    def startup_warnings(self) -> list[str]:
        warnings: list[str] = []
        if self.env == "prod" and self.effective_queue_backend != "redis":
            warnings.append("production is running with the in-memory queue; jobs are not durable")
        if self.env == "prod" and self.is_sqlite:
            warnings.append("production is using SQLite; PostgreSQL is required for RLS")
        if self.env == "prod" and not self.metrics_token:
            warnings.append("TP_METRICS_TOKEN is empty; /metrics is restricted to internal callers")
        return warnings

    def ensure_dirs(self) -> None:
        Path(self.upload_dir).mkdir(parents=True, exist_ok=True)
        if self.is_sqlite:
            # sqlite URL: sqlite+aiosqlite:///./data/ticketpilot.db
            raw = self.database_url.split("///", 1)[-1]
            db_path = Path(raw)
            if not db_path.is_absolute():
                db_path = BASE_DIR / db_path
            db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def new_secret(prefix: str = "") -> str:
    return f"{prefix}{secrets.token_urlsafe(24)}"
