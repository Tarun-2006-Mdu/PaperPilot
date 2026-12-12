from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "PaperPilot AI"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    # Security & Auth
    secret_key: str = Field(default="dev-insecure-change-me-before-production-deployment-64chars")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    api_rate_limit_per_minute: int = 120

    # Database
    database_url: str = "postgresql+asyncpg://paperpilot:paperpilot_dev_password@localhost:5432/paperpilot"
    database_url_sync: str = "postgresql+psycopg://paperpilot:paperpilot_dev_password@localhost:5432/paperpilot"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "paperpilot_chunks"

    # Academic Providers
    semantic_scholar_api_key: str = ""
    semantic_scholar_min_interval_seconds: float = 1.25
    openalex_api_key: str = ""
    openalex_mailto: str = ""
    crossref_mailto: str = ""
    unpaywall_email: str = ""

    # LLM Providers
    llm_provider: str = "groq"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_fallback_model: str = ""
    ollama_base_url: str = "http://ollama:11434"
    ollama_model: str = "llama3.2"
    llm_timeout_seconds: float = 60.0
    llm_max_context_chars: int = 24000
    llm_max_output_tokens: int = 4096

    # Embeddings
    embedding_model_name: str = "BAAI/bge-small-en-v1.5"
    embedding_device: str = "cpu"
    embedding_dimension: int = 384

    # Storage & Uploads
    storage_dir: str = "./storage"
    pdf_storage_dir: str = "./storage/pdfs"
    report_storage_dir: str = "./storage/reports"
    max_upload_size_mb: int = 50

    @field_validator("semantic_scholar_min_interval_seconds")
    @classmethod
    def enforce_min_interval(cls, value: float) -> float:
        # Enforce at least 1.25 seconds globally to protect the 1 req/s quota
        return max(value, 1.25)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    def ensure_storage_dirs(self) -> None:
        Path(self.storage_dir).mkdir(parents=True, exist_ok=True)
        Path(self.pdf_storage_dir).mkdir(parents=True, exist_ok=True)
        Path(self.report_storage_dir).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_storage_dirs()
    return settings
