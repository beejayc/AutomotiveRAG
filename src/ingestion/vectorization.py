"""Sections 4.3, 4.4 & 4.5: Dual-Vector Preparation, Deterministic Point IDs & Sizing.

Implements:
- **Section 4.3:**
  - Config-driven ``DenseEmbedder`` (default: FastEmbed ``BAAI/bge-base-en-v1.5``
    768-dim; deployment switch: Gemini Embedding API ``gemini-embedding-001``
    768-dim; offline test switch: deterministic ``mock`` unit vectors).
  - ``SparseEmbedder`` (FastEmbed ``Qdrant/bm25`` with Qdrant IDF modifier,
    plus deterministic ``lexical`` BM25-compatible fallback for zero-download tests).
  - Exact-token BM25 enrichment (``build_text_sparse``) across all 5 doc types,
    including regex extraction of DTC codes and Recall IDs from complaint ``CDESCR``.
- **Section 4.4:**
  - Deterministic idempotent ``point_id = uuid5(NAMESPACE_DNS, f"{doc_type}:{source_id}:{chunk_index}")``.
  - Array-aware payload assembly matching ``qdrant_points.parquet`` schema.
  - Complaint volume-control filter (all 2020–2026 crash/fire/injury/death + all ``LDATE >= 20240101``).
- **Section 4.5:**
  - Qdrant Cloud Free Tier (1 GB RAM) footprint estimator with ``int8`` scalar quantization.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

from ingestion.canonicalizer import canonicalize_campaign_id
from ingestion.chunking import ChunkRecord
from ingestion.config import (
    EmbeddingConfig,
    QDRANT_COMPLAINT_RECENT_LDATE_MIN,
    QDRANT_FREE_TIER_RAM_BUDGET_MB,
)

# ---------------------------------------------------------------------------
# 1. Exact-Token Extraction & BM25 Enrichment (§4.3)
# ---------------------------------------------------------------------------

_DTC_IN_TEXT_RE = re.compile(r"\b([PCBU][0-3][0-9A-F]{3})\b", re.IGNORECASE)
_RECALL_IN_TEXT_RE = re.compile(r"\b(\d{2}[VECT]-?\d{3}(?:000)?)\b", re.IGNORECASE)
_ACTION_HYPHEN_RE = re.compile(r"^([A-Z]+)(\d{2})(\d{3})$")
_LEXICAL_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def extract_dtc_codes_from_text(text: str | None) -> list[str]:
    """Extract unique uppercase SAE J2012 DTC codes mentioned inside narrative text."""
    if not text:
        return []
    seen: set[str] = set()
    for match in _DTC_IN_TEXT_RE.finditer(text):
        code = match.group(1).upper()
        # Guard against common English words or false matches (require >= 2 digits)
        if sum(1 for ch in code[1:] if ch.isdigit()) >= 2:
            seen.add(code)
    return sorted(seen)


def extract_recall_ids_from_text(text: str | None) -> list[str]:
    """Extract & normalize unique NHTSA recall campaign IDs mentioned in text."""
    if not text:
        return []
    seen: set[str] = set()
    for match in _RECALL_IN_TEXT_RE.finditer(text):
        norm = canonicalize_campaign_id(match.group(1))
        if norm is not None:
            seen.add(norm.campaign_id)
    return sorted(seen)


def expand_action_number_variants(action_number: str | None) -> list[str]:
    """Return both compact and hyphenated forms (e.g. ``PE24001`` & ``PE24-001``)."""
    if not action_number:
        return []
    clean = action_number.strip().upper()
    compact = clean.replace("-", "")
    variants = [compact]
    match = _ACTION_HYPHEN_RE.match(compact)
    if match:
        prefix, yy, num = match.groups()
        hyphenated = f"{prefix}{yy}-{num}"
        if hyphenated not in variants:
            variants.append(hyphenated)
    elif clean not in variants:
        variants.append(clean)
    return variants


def build_text_sparse(
    chunk: ChunkRecord,
    source_meta: dict[str, Any] | None = None,
) -> tuple[str, list[str], list[str]]:
    """Build BM25-enriched ``text_sparse`` per Section 4.3.

    Returns ``(text_sparse, enriched_campaign_ids, enriched_dtc_codes)``.
    """
    meta = source_meta or {}
    extra_tokens: list[str] = []
    campaign_ids = set(chunk.campaign_ids)
    dtc_codes = set(chunk.dtc_codes)

    if chunk.doc_type == "recall":
        cid = chunk.source_id
        norm = canonicalize_campaign_id(cid)
        if norm is not None:
            extra_tokens.extend([norm.campaign_id, norm.campaign_id_9])
            campaign_ids.add(norm.campaign_id)
        for mfg_cno in meta.get("mfg_campaign_numbers") or []:
            extra_tokens.append(str(mfg_cno))
        for ptno in meta.get("mfr_part_numbers") or []:
            extra_tokens.append(str(ptno))
        if fmvss := meta.get("fmvss"):
            extra_tokens.append(f"FMVSS {fmvss}")
            extra_tokens.append(str(fmvss))

    elif chunk.doc_type == "tsb":
        extra_tokens.append(chunk.source_id)
        if doc_id := meta.get("tsb_doc_id"):
            extra_tokens.append(str(doc_id))
        if sw_id := meta.get("mfr_campaign_sw_id"):
            extra_tokens.append(str(sw_id))

    elif chunk.doc_type == "investigation":
        extra_tokens.extend(expand_action_number_variants(chunk.source_id))
        for cid in sorted(campaign_ids):
            norm = canonicalize_campaign_id(cid)
            if norm is not None:
                extra_tokens.extend([norm.campaign_id, norm.campaign_id_9])

    elif chunk.doc_type == "complaint":
        extracted_dtcs = extract_dtc_codes_from_text(chunk.body)
        extracted_recalls = extract_recall_ids_from_text(chunk.body)
        dtc_codes.update(extracted_dtcs)
        campaign_ids.update(extracted_recalls)
        extra_tokens.extend(extracted_dtcs)
        for cid in extracted_recalls:
            norm = canonicalize_campaign_id(cid)
            if norm is not None:
                extra_tokens.extend([norm.campaign_id, norm.campaign_id_9])

    elif chunk.doc_type == "dtc":
        extra_tokens.extend(sorted(dtc_codes))

    # Deduplicate extra tokens while preserving order
    dedup_extra: list[str] = []
    seen_tok: set[str] = set()
    for tok in extra_tokens:
        t = tok.strip()
        if t and t not in seen_tok:
            seen_tok.add(t)
            dedup_extra.append(t)

    if dedup_extra:
        text_sparse = f"{chunk.text_dense}\nExact IDs: {' '.join(dedup_extra)}"
    else:
        text_sparse = chunk.text_dense

    return text_sparse, sorted(campaign_ids), sorted(dtc_codes)


# ---------------------------------------------------------------------------
# 2. Config-Driven Dense & Sparse Embedders (§4.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SparseVector:
    """Qdrant sparse vector representation (parallel sorted indices & float values)."""

    indices: list[int]
    values: list[float]


class DenseEmbedder:
    """Config-driven dense embedder: FastEmbed BAAI/bge default, Gemini API for deployment."""

    def __init__(self, config: EmbeddingConfig | None = None) -> None:
        self.config = config or EmbeddingConfig()
        self._client: Any = None

    def _init_backend(self) -> None:
        if self._client is not None:
            return
        if self.config.dense_provider == "fastembed":
            from fastembed import TextEmbedding  # type: ignore[import-not-found]

            try:
                import onnxruntime as ort  # type: ignore[import-not-found]

                if hasattr(ort, "preload_dlls"):
                    ort.preload_dlls()
                avail = ort.get_available_providers()
                providers = (
                    ["CUDAExecutionProvider", "CPUExecutionProvider"]
                    if "CUDAExecutionProvider" in avail
                    else ["CPUExecutionProvider"]
                )
            except Exception:
                providers = None

            if providers is not None:
                self._client = TextEmbedding(
                    model_name=self.config.dense_model, providers=providers
                )
            else:
                self._client = TextEmbedding(model_name=self.config.dense_model)
        elif self.config.dense_provider == "gemini":
            from google import genai  # type: ignore[import-not-found]

            api_key = os.environ.get("GEMINI_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY environment variable is required for dense_provider='gemini'"
                )
            self._client = genai.Client(api_key=api_key)
        elif self.config.dense_provider == "mock":
            self._client = "mock"
        else:
            raise ValueError(f"Unsupported dense_provider: {self.config.dense_provider!r}")

    def _mock_embed_one(self, text: str) -> list[float]:
        """Deterministic unit-normalized vector for fast offline/CI tests."""
        dim = self.config.dense_dim
        vec: list[float] = []
        counter = 0
        while len(vec) < dim:
            digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
            for i in range(0, len(digest), 4):
                if len(vec) >= dim:
                    break
                val = int.from_bytes(digest[i : i + 4], "big") / 0xFFFFFFFF
                vec.append(val * 2.0 - 1.0)
            counter += 1
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of texts into ``dense_dim``-dimensional float vectors."""
        if not texts:
            return []
        self._init_backend()

        if self.config.dense_provider == "mock":
            return [self._mock_embed_one(t) for t in texts]

        if self.config.dense_provider == "fastembed":
            vectors = list(
                self._client.embed(list(texts), batch_size=self.config.batch_size)
            )
            return [list(map(float, v)) for v in vectors]

        # Gemini Embedding API (batched)
        from google.genai import types  # type: ignore[import-not-found]

        all_vecs: list[list[float]] = []
        bs = self.config.batch_size
        for i in range(0, len(texts), bs):
            batch = list(texts[i : i + bs])
            resp = self._client.models.embed_content(
                model=self.config.dense_model,
                contents=batch,
                config=types.EmbedContentConfig(
                    output_dimensionality=self.config.dense_dim
                ),
            )
            for emb in resp.embeddings:
                all_vecs.append(list(map(float, emb.values)))
        return all_vecs


class SparseEmbedder:
    """Sparse BM25 embedder (FastEmbed ``Qdrant/bm25`` or deterministic ``lexical`` fallback)."""

    def __init__(self, config: EmbeddingConfig | None = None) -> None:
        self.config = config or EmbeddingConfig()
        self._client: Any = None

    def _init_backend(self) -> None:
        if self._client is not None:
            return
        if self.config.sparse_provider == "fastembed":
            from fastembed import SparseTextEmbedding  # type: ignore[import-not-found]

            self._client = SparseTextEmbedding(model_name=self.config.sparse_model)
        elif self.config.sparse_provider == "lexical":
            self._client = "lexical"
        else:
            raise ValueError(f"Unsupported sparse_provider: {self.config.sparse_provider!r}")

    @staticmethod
    def _lexical_sparse_one(text: str) -> SparseVector:
        """Deterministic hashed BM25-style TF sparse vector (for Qdrant IDF modifier)."""
        tokens = [t.lower() for t in _LEXICAL_TOKEN_RE.findall(text)]
        if not tokens:
            return SparseVector(indices=[], values=[])
        counts = Counter(tokens)
        idx_map: dict[int, float] = {}
        for tok, tf in counts.items():
            # 31-bit positive integer bucket
            bucket = int(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).hexdigest(), 16) & 0x7FFFFFFF
            # Sublinear BM25-like term frequency weight
            weight = (tf * 2.2) / (tf + 1.2)
            idx_map[bucket] = idx_map.get(bucket, 0.0) + weight
        sorted_items = sorted(idx_map.items())
        return SparseVector(
            indices=[k for k, _ in sorted_items],
            values=[round(v, 6) for _, v in sorted_items],
        )

    def embed(self, texts: Sequence[str]) -> list[SparseVector]:
        """Generate sparse vectors for a sequence of ``text_sparse`` strings."""
        if not texts:
            return []
        self._init_backend()

        if self.config.sparse_provider == "lexical":
            return [self._lexical_sparse_one(t) for t in texts]

        out: list[SparseVector] = []
        for sv in self._client.embed(list(texts), batch_size=self.config.batch_size):
            out.append(
                SparseVector(
                    indices=[int(i) for i in sv.indices.tolist()],
                    values=[float(v) for v in sv.values.tolist()],
                )
            )
        return out


# ---------------------------------------------------------------------------
# 3. Deterministic Point IDs, Volume Control & Parquet Export (§4.4)
# ---------------------------------------------------------------------------


def make_point_id(doc_type: str, source_id: str, chunk_index: int = 0) -> str:
    """Deterministic UUIDv5 point ID for 100% idempotent Qdrant upserts (§4.4)."""
    seed = f"{doc_type}:{source_id}:{chunk_index}"
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, seed))


def filter_complaints_for_qdrant(
    complaints: Iterable[dict[str, Any]],
    *,
    recent_ldate_min: int = QDRANT_COMPLAINT_RECENT_LDATE_MIN,
) -> list[dict[str, Any]]:
    """Apply Section 2.2 / 4.5 complaint volume-control window for Qdrant indexing.

    Keeps:
    - All crash / fire / injury / death complaints (2020–2026)
    - All recent complaints with ``ldate_int >= recent_ldate_min`` (default ``20240101``)
    """
    kept: list[dict[str, Any]] = []
    for rec in complaints:
        is_severe = (
            bool(rec.get("crash"))
            or bool(rec.get("fire"))
            or (rec.get("injured") or 0) > 0
            or (rec.get("deaths") or 0) > 0
        )
        ldate = rec.get("ldate_int") or 0
        if is_severe or ldate >= recent_ldate_min:
            kept.append(rec)
    return kept


def build_qdrant_points(
    chunks: Sequence[ChunkRecord],
    *,
    source_meta_by_key: dict[tuple[str, str], dict[str, Any]] | None = None,
    embedding_config: EmbeddingConfig | None = None,
    compute_vectors: bool = True,
) -> list[dict[str, Any]]:
    """Assemble Section 4.3/4.4 Qdrant point dicts ready for Parquet & upsert."""
    meta_lookup = source_meta_by_key or {}
    points: list[dict[str, Any]] = []
    dense_inputs: list[str] = []
    sparse_inputs: list[str] = []

    for chunk in chunks:
        meta = meta_lookup.get((chunk.doc_type, chunk.source_id))
        text_sparse, campaign_ids, dtc_codes = build_text_sparse(chunk, meta)
        point_id = make_point_id(chunk.doc_type, chunk.source_id, chunk.chunk_index)

        points.append(
            {
                "point_id": point_id,
                "doc_type": chunk.doc_type,
                "source_authority": chunk.source_authority,
                "makes": chunk.makes,
                "models": chunk.models,
                "years": chunk.years,
                "vehicle_keys": chunk.vehicle_keys,
                "component_l1s": chunk.component_l1s,
                "component_ids": chunk.component_ids,
                "campaign_ids": campaign_ids,
                "dtc_codes": dtc_codes,
                "crash_flag": chunk.crash_flag,
                "fire_flag": chunk.fire_flag,
                "do_not_drive": chunk.do_not_drive,
                "park_outside": chunk.park_outside,
                "event_date": chunk.event_date,
                "source_url": chunk.source_url,
                "parent_id": chunk.parent_id,
                "source_id": chunk.source_id,
                "chunk_index": chunk.chunk_index,
                "text": chunk.text_dense,
                "text_dense": chunk.text_dense,
                "text_sparse": text_sparse,
                "dense_vector": None,
                "sparse_indices": [],
                "sparse_values": [],
            }
        )
        dense_inputs.append(chunk.text_dense)
        sparse_inputs.append(text_sparse)

    if compute_vectors and points:
        cfg = embedding_config or EmbeddingConfig()
        dense_embedder = DenseEmbedder(cfg)
        sparse_embedder = SparseEmbedder(cfg)

        dense_vecs = dense_embedder.embed(dense_inputs)
        sparse_vecs = sparse_embedder.embed(sparse_inputs)

        for pt, dvec, svec in zip(points, dense_vecs, sparse_vecs):
            pt["dense_vector"] = dvec
            pt["sparse_indices"] = svec.indices
            pt["sparse_values"] = svec.values

    return points


QDRANT_POINTS_ARROW_SCHEMA = pa.schema(
    [
        ("point_id", pa.string()),
        ("doc_type", pa.string()),
        ("source_authority", pa.string()),
        ("makes", pa.list_(pa.string())),
        ("models", pa.list_(pa.string())),
        ("years", pa.list_(pa.int32())),
        ("vehicle_keys", pa.list_(pa.string())),
        ("component_l1s", pa.list_(pa.string())),
        ("component_ids", pa.list_(pa.string())),
        ("campaign_ids", pa.list_(pa.string())),
        ("dtc_codes", pa.list_(pa.string())),
        ("crash_flag", pa.bool_()),
        ("fire_flag", pa.bool_()),
        ("do_not_drive", pa.bool_()),
        ("park_outside", pa.bool_()),
        ("event_date", pa.int32()),
        ("source_url", pa.string()),
        ("parent_id", pa.string()),
        ("source_id", pa.string()),
        ("chunk_index", pa.int32()),
        ("text", pa.string()),
        ("text_dense", pa.string()),
        ("text_sparse", pa.string()),
        ("dense_vector", pa.list_(pa.float32())),
        ("sparse_indices", pa.list_(pa.int32())),
        ("sparse_values", pa.list_(pa.float32())),
    ]
)


def write_qdrant_points_parquet(
    points: list[dict[str, Any]],
    output_path: Path | str,
) -> Path:
    """Persist Qdrant Gold points to ``qdrant_points.parquet`` (ZSTD compressed)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(points, schema=QDRANT_POINTS_ARROW_SCHEMA)
    pq.write_table(table, out, compression="zstd")
    return out


# ---------------------------------------------------------------------------
# 4. Qdrant Cloud Free Tier (1 GB RAM) Sizing Estimator (§4.5 & §7 Gate 3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QdrantRamEstimate:
    """Estimated Qdrant RAM footprint per Section 4.5."""

    point_count: int
    dense_dim: int
    quantized_int8: bool
    dense_mb: float
    sparse_mb: float
    payload_and_hnsw_mb: float
    total_mb: float
    within_free_tier_budget: bool


def estimate_qdrant_ram_mb(
    point_count: int,
    *,
    dense_dim: int = 768,
    quantized_int8: bool = True,
    budget_mb: float = QDRANT_FREE_TIER_RAM_BUDGET_MB,
) -> QdrantRamEstimate:
    """Estimate Qdrant RAM footprint (calibrated to §4.5: 120k pts @ 768-dim ≈ 330 MB)."""
    bytes_per_dim = 1 if quantized_int8 else 4
    dense_mb = (point_count * dense_dim * bytes_per_dim) / (1024 * 1024)
    # ~100 MB sparse BM25 + ~140 MB payload indexes & HNSW per 120k points
    sparse_mb = (point_count / 120_000) * 100.0
    payload_hnsw_mb = (point_count / 120_000) * 140.0
    total_mb = dense_mb + sparse_mb + payload_hnsw_mb
    return QdrantRamEstimate(
        point_count=point_count,
        dense_dim=dense_dim,
        quantized_int8=quantized_int8,
        dense_mb=round(dense_mb, 2),
        sparse_mb=round(sparse_mb, 2),
        payload_and_hnsw_mb=round(payload_hnsw_mb, 2),
        total_mb=round(total_mb, 2),
        within_free_tier_budget=total_mb <= budget_mb,
    )
