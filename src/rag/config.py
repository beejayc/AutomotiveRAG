"""Typed, fail-fast configuration for the AutoSafety Intelligence RAG backend."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from ingestion.config import (
    DEFAULT_DENSE_MODEL_FASTEMBED,
    DEFAULT_SPARSE_MODEL,
    MODEL_YEAR_MAX,
    MODEL_YEAR_MIN,
    TARGET_OEMS,
)
from ingestion.qdrant_collection import (
    COLLECTION_NAME,
    DOC_TYPE_AUTHORITY_MAP,
    VALID_DOC_TYPES,
    VALID_SOURCE_AUTHORITIES,
)

__all__ = [
    "COLLECTION_NAME",
    "DEFAULT_DENSE_MODEL_FASTEMBED",
    "DEFAULT_SPARSE_MODEL",
    "DOC_TYPE_AUTHORITY_MAP",
    "MODEL_YEAR_MAX",
    "MODEL_YEAR_MIN",
    "TARGET_OEMS",
    "VALID_DOC_TYPES",
    "VALID_SOURCE_AUTHORITIES",
    "RagSettings",
    "get_settings",
]


def _has_secret(value: SecretStr | None) -> bool:
    """Return True if a SecretStr is set and non-empty."""
    return value is not None and bool(value.get_secret_value().strip())


class RagSettings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env file.

    All sensitive credentials are typed as ``SecretStr`` so they are automatically
    masked in ``repr()``, ``str()``, and structured logs.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Deployment environment
    app_env: Literal["development", "staging", "production"] = "development"

    # OpenRouter generative LLM settings
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_planner_model: str = "google/gemini-4-hydrogen"
    openrouter_drafter_model: str = "google/gemini-3.8-flash"
    openrouter_fast_model: str = "google/gemini-3.8-flash"

    # Direct Google GenAI v1beta calibrated decision model
    google_api_key: SecretStr | None = None
    decision_model: str = "gemini-decision-1"
    decision_backend: Literal["gemini", "mock"] = "gemini"

    # Qdrant Cloud hybrid retrieval
    qdrant_url: str | None = None
    qdrant_api_key: SecretStr | None = None
    qdrant_collection: str = COLLECTION_NAME
    dense_embedding_model: str = DEFAULT_DENSE_MODEL_FASTEMBED
    sparse_embedding_model: str = DEFAULT_SPARSE_MODEL

    # Neo4j AuraDB Knowledge Graph (Phase 2)
    neo4j_uri: str | None = None
    neo4j_username: str = "neo4j"
    neo4j_password: SecretStr | None = None
    neo4j_database: str = "neo4j"
    enable_graph_text_to_cypher: bool = True
    graph_query_timeout_seconds: float = Field(default=6.0, ge=1.0, le=30.0)
    graph_max_results: int = Field(default=15, ge=1, le=50)

    # PostgreSQL (LangGraph checkpointer + usage_events analytics)
    database_url: SecretStr | None = None

    # LangSmith observability (active for local testing when app_env == "development")
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "autosafety-rag-dev"
    # Legacy LangChain env var aliases supported automatically for convenience
    langchain_tracing_v2: bool = False
    langchain_api_key: SecretStr | None = None
    langchain_project: str | None = None

    # Langfuse Cloud observability (active in staging/production deployments)
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # Admin metrics endpoint authentication
    admin_metrics_token: SecretStr | None = None

    # Feature flags & runtime limits
    enable_graph_retriever: bool = False
    expose_execution_trace: bool = True
    max_grader_retries: int = Field(default=3, ge=0, le=10)
    max_validator_repairs: int = Field(default=1, ge=0, le=3)
    data_as_of: str = "2026-12-05"

    def validate_production_secrets(self) -> None:
        """Fail fast when running in production if required secrets are missing."""
        if self.app_env != "production":
            return

        missing: list[str] = []
        if not _has_secret(self.openrouter_api_key):
            missing.append("OPENROUTER_API_KEY")
        if self.decision_backend == "gemini" and not _has_secret(self.google_api_key):
            missing.append("GOOGLE_API_KEY")
        if not (self.qdrant_url and self.qdrant_url.strip()):
            missing.append("QDRANT_URL")
        if not _has_secret(self.qdrant_api_key):
            missing.append("QDRANT_API_KEY")
        if not _has_secret(self.database_url):
            missing.append("DATABASE_URL")
        if not _has_secret(self.admin_metrics_token):
            missing.append("ADMIN_METRICS_TOKEN")
        if self.enable_graph_retriever:
            if not (self.neo4j_uri and self.neo4j_uri.strip()):
                missing.append("NEO4J_URI")
            if not _has_secret(self.neo4j_password):
                missing.append("NEO4J_PASSWORD")

        if missing:
            joined = ", ".join(missing)
            raise ValueError(
                f"Missing required production configuration variable(s): {joined}"
            )


@lru_cache(maxsize=1)
def get_settings() -> RagSettings:
    """Return a cached ``RagSettings`` instance."""
    return RagSettings()
