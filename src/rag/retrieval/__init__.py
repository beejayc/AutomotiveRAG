"""Retrieval adapters and registry for AutoSafety Intelligence (Qdrant + vPIC + Neo4j Graph)."""

from rag.retrieval.base import RetrieverAdapter, RetrieverRegistry
from rag.retrieval.cypher_guard import UnsafeCypherError, validate_readonly_cypher
from rag.retrieval.knowledge_graph import Neo4jGraphRetriever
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
    "Neo4jGraphRetriever",
    "QdrantHybridRetriever",
    "QueryEmbedder",
    "QueryEmbedderProtocol",
    "RetrieverAdapter",
    "RetrieverRegistry",
    "UnsafeCypherError",
    "VPIC_DECODE_URL_TEMPLATE",
    "VPICVinRetriever",
    "VinDecodeResult",
    "build_qdrant_filter",
    "extract_vin",
    "is_valid_vin",
    "validate_readonly_cypher",
]
