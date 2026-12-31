from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "ITutor"
    app_env: str = "development"
    app_debug: bool = True
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database
    database_url: str = "sqlite+aiosqlite:///./itutor_dev.db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Auth / security
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_minutes: int = 1440
    rate_limit_per_minute: int = 120

    # Model provider (OpenAI compatible)
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_timeout: float = 60.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.4
    llm_max_tokens: int = 1024
    llm_monthly_token_budget: int = 2_000_000

    # Embeddings (platform-level key; independent from llm_api_key; never logged / returned)
    embedding_model: str = "text-embedding-3-small"
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_dimensions: int = 0  # 0 = do not enforce a fixed dimension
    embedding_timeout: float = 30.0
    embedding_max_retries: int = 2
    embedding_batch_size: int = 32
    embedding_max_input_chars: int = 2000
    # retrieval defaults (EMBEDDING_MIN_SCORE needs calibration per model; see RAG2_DESIGN §6)
    embedding_top_k: int = 6
    embedding_min_score: float = 0.30
    retrieval_max_injected: int = 3
    retrieval_max_injected_chars: int = 1500
    chunk_max_chars: int = 1200

    # Uploads
    upload_max_mb: int = 20
    upload_dir: str = "./uploads"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key.strip())

    @property
    def embedding_configured(self) -> bool:
        return bool(self.embedding_api_key.strip() and self.embedding_base_url.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
