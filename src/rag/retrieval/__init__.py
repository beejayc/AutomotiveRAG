"""Retrieval adapters and registry for AutoSafety Intelligence (v1 Qdrant + vPIC)."""

from rag.retrieval.base import RetrieverAdapter, RetrieverRegistry
from rag.retrieval.qdrant_hybrid import (
    QdrantHybridRetriever,
    QueryEmbedder,
    QueryEmbedderProtocol,
    build_qdrant_filter,
)
from rag.retrieval.vpic_vin import (
    VPIC_DECODE_URL_TEMPLATE,
    VPICVinRetriever,
    VinDecodeResult,
    extract_vin,
    is_valid_vin,
)

__all__ = [
    "QdrantHybridRetriever",
    "QueryEmbedder",
    "QueryEmbedderProtocol",
    "RetrieverAdapter",
    "RetrieverRegistry",
    "VPIC_DECODE_URL_TEMPLATE",
    "VPICVinRetriever",
    "VinDecodeResult",
    "build_qdrant_filter",
    "extract_vin",
    "is_valid_vin",
]
