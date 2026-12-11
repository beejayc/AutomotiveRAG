"""Qdrant Hybrid Retriever (Dense BGE + Sparse BM25 + RRF + Payload Filters)."""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Protocol, runtime_checkable

from qdrant_client import QdrantClient, models

from rag.config import (
    COLLECTION_NAME,
    DEFAULT_DENSE_MODEL_FASTEMBED,
    DEFAULT_SPARSE_MODEL,
    DOC_TYPE_AUTHORITY_MAP,
    RagSettings,
)
from rag.schemas import EvidenceItem, SubQuery

logger = logging.getLogger(__name__)


@runtime_checkable
class QueryEmbedderProtocol(Protocol):
    """Minimal interface for embedding a single search query into dense + sparse vectors."""

    def embed_dense(self, text: str) -> list[float]: ...

    def embed_sparse(self, text: str) -> models.SparseVector: ...


class QueryEmbedder:
    """Thread-safe CPU FastEmbed dense (BGE) + sparse (BM25) query embedder.

    Uses per-model locks so concurrent ``asyncio.to_thread`` sub-queries never
    load duplicate ONNX model instances into RAM (which would otherwise spike
    memory and starve CPU on constrained containers such as Railway).
    """

    def __init__(
        self,
        *,
        dense_model: str = DEFAULT_DENSE_MODEL_FASTEMBED,
        sparse_model: str = DEFAULT_SPARSE_MODEL,
        onnx_threads: int = 2,
    ) -> None:
        self.dense_model_name = dense_model
        self.sparse_model_name = sparse_model
        self._onnx_threads = max(1, onnx_threads)
        self._dense_model: Any | None = None
        self._sparse_model: Any | None = None
        self._dense_lock = threading.Lock()
        self._sparse_lock = threading.Lock()

    def _get_dense_model(self) -> Any:
        if self._dense_model is None:
            with self._dense_lock:
                if self._dense_model is None:
                    from fastembed import TextEmbedding

                    self._dense_model = TextEmbedding(
                        model_name=self.dense_model_name,
                        threads=self._onnx_threads,
                    )
        return self._dense_model

    def _get_sparse_model(self) -> Any:
        if self._sparse_model is None:
            with self._sparse_lock:
                if self._sparse_model is None:
                    from fastembed import SparseTextEmbedding

                    self._sparse_model = SparseTextEmbedding(
                        model_name=self.sparse_model_name,
                        threads=self._onnx_threads,
                    )
        return self._sparse_model

    def warmup(self) -> None:
        """Eagerly load both dense and sparse ONNX models once at startup."""
        self._get_dense_model()
        self._get_sparse_model()

    def embed_dense(self, text: str) -> list[float]:
        """Embed ``text`` into a 768-dim dense float vector."""
        model = self._get_dense_model()
        with self._dense_lock:
            vec = next(iter(model.query_embed(text)))
        return [float(x) for x in vec]

    def embed_sparse(self, text: str) -> models.SparseVector:
        """Embed ``text`` into a BM25 ``models.SparseVector``."""
        model = self._get_sparse_model()
        with self._sparse_lock:
            sparse = next(iter(model.query_embed(text)))
        return models.SparseVector(
            indices=[int(i) for i in sparse.indices],
            values=[float(v) for v in sparse.values],
        )


def build_qdrant_filter(sub_query: SubQuery) -> models.Filter | None:
    """Translate structured ``SubQuery`` filter fields into a Qdrant ``Filter``.

    Field names match ``src/ingestion/qdrant_collection.py`` payload indexes exactly.
    Returns ``None`` when no structured filters are set.
    """
    must_conditions: list[models.Condition] = []

    field_mappings: list[tuple[str, list[Any]]] = [
        ("doc_type", list(sub_query.doc_types)),
        ("vehicle_keys", list(sub_query.vehicle_keys)),
        ("makes", [m.strip().upper() for m in sub_query.makes if m.strip()]),
        ("models", [m.strip().upper() for m in sub_query.models if m.strip()]),
        ("years", list(sub_query.years)),
        ("dtc_codes", [c.strip().upper() for c in sub_query.dtc_codes if c.strip()]),
        (
            "campaign_ids",
            [c.strip().upper() for c in sub_query.campaign_ids if c.strip()],
        ),
    ]

    for field_name, values in field_mappings:
        if values:
            must_conditions.append(
                models.FieldCondition(
                    key=field_name,
                    match=models.MatchAny(any=values),
                )
            )

    if not must_conditions:
        return None
    return models.Filter(must=must_conditions)


def _scored_point_to_evidence_item(
    point: Any,
    *,
    sub_query_id: str,
) -> EvidenceItem:
    payload: dict[str, Any] = dict(getattr(point, "payload", None) or {})
    doc_type = str(payload.get("doc_type") or "")
    source_authority = str(
        payload.get("source_authority") or DOC_TYPE_AUTHORITY_MAP.get(doc_type, "")
    )
    return EvidenceItem(
        point_id=str(getattr(point, "id", "")),
        doc_type=doc_type,  # type: ignore[arg-type]
        source_authority=source_authority,  # type: ignore[arg-type]
        source_id=str(payload.get("source_id") or ""),
        parent_id=payload.get("parent_id"),
        vehicle_keys=list(payload.get("vehicle_keys") or []),
        campaign_ids=list(payload.get("campaign_ids") or []),
        dtc_codes=list(payload.get("dtc_codes") or []),
        do_not_drive=bool(payload.get("do_not_drive", False)),
        park_outside=bool(payload.get("park_outside", False)),
        crash_flag=bool(payload.get("crash_flag", False)),
        fire_flag=bool(payload.get("fire_flag", False)),
        event_date=payload.get("event_date"),
        source_url=payload.get("source_url"),
        text=str(payload.get("text") or ""),
        retrieval_score=float(getattr(point, "score", 0.0) or 0.0),
        sub_query_id=sub_query_id,
    )


class QdrantHybridRetriever:
    """Hybrid Dense + Sparse BM25 RRF retriever over ``automotive_safety_v1``."""

    datasource_name: str = "qdrant_hybrid"

    def __init__(
        self,
        *,
        client: Any,
        embedder: QueryEmbedderProtocol | None = None,
        collection_name: str = COLLECTION_NAME,
        prefetch_multiplier: int = 3,
    ) -> None:
        self._client = client
        self._embedder: QueryEmbedderProtocol = embedder or QueryEmbedder()
        self.collection_name = collection_name
        self.prefetch_multiplier = max(1, prefetch_multiplier)

    def warmup(self) -> None:
        """Pre-load local embedding models if supported by the active embedder."""
        warmup_fn = getattr(self._embedder, "warmup", None)
        if callable(warmup_fn):
            warmup_fn()

    @classmethod
    def from_settings(
        cls,
        settings: RagSettings,
        *,
        embedder: QueryEmbedderProtocol | None = None,
        timeout: float = 15.0,
    ) -> "QdrantHybridRetriever":
        """Build a live ``QdrantHybridRetriever`` from ``RagSettings``."""
        if not settings.qdrant_url or not settings.qdrant_url.strip():
            raise ValueError("QDRANT_URL is required to create QdrantHybridRetriever.")
        api_key = (
            settings.qdrant_api_key.get_secret_value()
            if settings.qdrant_api_key is not None
            else None
        )
        client = QdrantClient(
            url=settings.qdrant_url.strip(),
            api_key=api_key,
            timeout=timeout,
        )
        return cls(
            client=client,
            embedder=embedder
            or QueryEmbedder(
                dense_model=settings.dense_embedding_model,
                sparse_model=settings.sparse_embedding_model,
            ),
            collection_name=settings.qdrant_collection,
        )

    def _query_sync(self, sub_query: SubQuery) -> list[EvidenceItem]:
        dense_vec = self._embedder.embed_dense(sub_query.query_text)
        sparse_vec = self._embedder.embed_sparse(sub_query.query_text)
        qdrant_filter = build_qdrant_filter(sub_query)
        prefetch_limit = max(sub_query.top_k * self.prefetch_multiplier, 20)

        response = self._client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                models.Prefetch(
                    query=dense_vec,
                    using="dense",
                    limit=prefetch_limit,
                    filter=qdrant_filter,
                ),
                models.Prefetch(
                    query=sparse_vec,
                    using="sparse",
                    limit=prefetch_limit,
                    filter=qdrant_filter,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=qdrant_filter,
            limit=sub_query.top_k,
            with_payload=True,
        )

        points = getattr(response, "points", response) or []
        return [
            _scored_point_to_evidence_item(pt, sub_query_id=sub_query.id)
            for pt in points
        ]

    async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]:
        """Execute hybrid dense+sparse RRF search for ``sub_query``."""
        return await asyncio.to_thread(self._query_sync, sub_query)
