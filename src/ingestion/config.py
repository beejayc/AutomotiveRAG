"""Shared configuration and PoC scope constants for AutomotiveRAG ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

# Default workspace-relative data paths
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAWDATA_DIR = PROJECT_ROOT / "dataset" / "rawdata"
DEFAULT_BRONZE_ROOT = PROJECT_ROOT / "data" / "bronze"
DEFAULT_SILVER_ROOT = PROJECT_ROOT / "data" / "silver"

# PoC Scope (§2.2 & §3.2)
MODEL_YEAR_MIN: int = 2018
MODEL_YEAR_MAX: int = 2026
UNKNOWN_MODEL_YEAR: int = 9999

# Target OEMs (8 high-volume makes from §2.2)
TARGET_OEMS: frozenset[str] = frozenset(
    {
        "TOYOTA",
        "HONDA",
        "FORD",
        "CHEVROLET",
        "TESLA",
        "HYUNDAI",
        "KIA",
        "SUBARU",
    }
)

# Complaint mileage bounds (§3.2)
MILEAGE_MIN_VALID: int = 1
MILEAGE_MAX_VALID: int = 500_000

# Complaint Qdrant volume-control window (§2.2 & §4.5)
QDRANT_COMPLAINT_RECENT_LDATE_MIN: int = 20240101
QDRANT_FREE_TIER_RAM_BUDGET_MB: float = 750.0

# Embedding & Sparse Vector Configuration (§4.3 & §8 Decision #1)
DenseProvider = Literal["fastembed", "gemini", "mock"]
SparseProvider = Literal["fastembed", "lexical"]

DEFAULT_DENSE_MODEL_FASTEMBED: str = "BAAI/bge-base-en-v1.5"
DEFAULT_DENSE_MODEL_GEMINI: str = "gemini-embedding-001"
DEFAULT_SPARSE_MODEL: str = "Qdrant/bm25"
DEFAULT_DENSE_DIM: int = 768


@dataclass(frozen=True)
class EmbeddingConfig:
    """Config-driven embedding selection (default: BAAI/bge FastEmbed; deploy: Gemini API)."""

    dense_provider: DenseProvider = "fastembed"
    dense_model: str = DEFAULT_DENSE_MODEL_FASTEMBED
    dense_dim: int = DEFAULT_DENSE_DIM
    sparse_provider: SparseProvider = "fastembed"
    sparse_model: str = DEFAULT_SPARSE_MODEL
    batch_size: int = 64

    @classmethod
    def for_gemini_deployment(
        cls,
        *,
        dense_model: str = DEFAULT_DENSE_MODEL_GEMINI,
        dense_dim: int = DEFAULT_DENSE_DIM,
        sparse_provider: SparseProvider = "fastembed",
        batch_size: int = 64,
    ) -> "EmbeddingConfig":
        """Factory for production reindexing with the Gemini Embedding API."""
        return cls(
            dense_provider="gemini",
            dense_model=dense_model,
            dense_dim=dense_dim,
            sparse_provider=sparse_provider,
            batch_size=batch_size,
        )

