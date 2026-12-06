"""Idempotent Qdrant Cloud Uploader for Section 4 Gold Artifacts.

Reads ``QDRANT_URL`` and ``QDRANT_API_KEY`` from ``.env`` (or environment),
provisions ``automotive_safety_v1`` per ``collection_schema.json`` (768-dim
Cosine dense + int8 Scalar Quantization + sparse BM25 with IDF + 15 payload
indexes), and streams ``qdrant_points.parquet`` in batches with retries.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from dotenv import load_dotenv
from qdrant_client import QdrantClient, models

from ingestion.config import PROJECT_ROOT
from ingestion.qdrant_collection import COLLECTION_NAME

DEFAULT_PARQUET_PATH = PROJECT_ROOT / "data" / "gold" / "qdrant" / "qdrant_points.parquet"
DEFAULT_SCHEMA_PATH = PROJECT_ROOT / "data" / "gold" / "qdrant" / "collection_schema.json"

_PAYLOAD_COLUMNS: tuple[str, ...] = (
    "doc_type",
    "source_authority",
    "makes",
    "models",
    "years",
    "vehicle_keys",
    "component_l1s",
    "component_ids",
    "campaign_ids",
    "dtc_codes",
    "crash_flag",
    "fire_flag",
    "do_not_drive",
    "park_outside",
    "event_date",
    "source_url",
    "parent_id",
    "source_id",
    "chunk_index",
    "text",
)

_SCHEMA_TYPE_MAP: dict[str, models.PayloadSchemaType] = {
    "keyword": models.PayloadSchemaType.KEYWORD,
    "integer": models.PayloadSchemaType.INTEGER,
    "bool": models.PayloadSchemaType.BOOL,
}


def load_qdrant_client(
    *,
    env_path: Path | None = None,
    timeout: float = 60.0,
    prefer_grpc: bool = False,
) -> QdrantClient:
    """Create a ``QdrantClient`` from ``.env`` / environment variables."""
    load_dotenv(dotenv_path=env_path or (PROJECT_ROOT / ".env"))
    url = (os.environ.get("QDRANT_URL") or "").strip()
    api_key = (os.environ.get("QDRANT_API_KEY") or "").strip()
    if not url:
        raise RuntimeError(
            "QDRANT_URL is not set. Create a .env file (see .env.example) with QDRANT_URL and QDRANT_API_KEY."
        )
    if not api_key:
        raise RuntimeError(
            "QDRANT_API_KEY is not set. Add QDRANT_API_KEY to your .env file."
        )
    return QdrantClient(
        url=url,
        api_key=api_key,
        timeout=timeout,
        prefer_grpc=prefer_grpc,
    )


def ensure_collection_and_indexes(
    client: QdrantClient,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    *,
    collection_name: str | None = None,
    recreate: bool = False,
) -> str:
    """Create (or verify) the Qdrant collection and all 15 payload indexes."""
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    target_collection = collection_name or schema.get("collection_name") or COLLECTION_NAME

    dense_cfg = schema["vectors"]["dense"]
    dense_dim = int(dense_cfg["size"])
    quant_cfg = dense_cfg.get("quantization_config", {}).get("scalar", {})

    exists = client.collection_exists(target_collection)
    if exists and recreate:
        client.delete_collection(target_collection)
        exists = False

    if not exists:
        client.create_collection(
            collection_name=target_collection,
            vectors_config={
                "dense": models.VectorParams(
                    size=dense_dim,
                    distance=models.Distance.COSINE,
                    on_disk=bool(dense_cfg.get("on_disk", False)),
                )
            },
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(
                    modifier=models.Modifier.IDF,
                )
            },
            quantization_config=models.ScalarQuantization(
                scalar=models.ScalarQuantizationConfig(
                    type=models.ScalarType.INT8,
                    always_ram=bool(quant_cfg.get("always_ram", True)),
                )
            ),
            # Defer HNSW indexing during bulk upload for faster ingestion on Free Tier
            optimizers_config=models.OptimizersConfigDiff(
                indexing_threshold=20_000,
            ),
        )

    # Create / verify all payload indexes (idempotent in Qdrant)
    for idx in schema.get("payload_indexes", []):
        field_name = idx["field_name"]
        field_schema = _SCHEMA_TYPE_MAP[idx["field_schema"]]
        client.create_payload_index(
            collection_name=target_collection,
            field_name=field_name,
            field_schema=field_schema,
        )

    return target_collection


def _row_to_point_struct(row: dict[str, Any]) -> models.PointStruct:
    payload = {col: row[col] for col in _PAYLOAD_COLUMNS}
    return models.PointStruct(
        id=row["point_id"],
        vector={
            "dense": row["dense_vector"],
            "sparse": models.SparseVector(
                indices=row["sparse_indices"],
                values=row["sparse_values"],
            ),
        },
        payload=payload,
    )


def upload_parquet_to_qdrant(
    client: QdrantClient,
    parquet_path: Path = DEFAULT_PARQUET_PATH,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    *,
    collection_name: str | None = None,
    batch_size: int = 256,
    limit: int | None = None,
    resume_offset: int = 0,
    recreate: bool = False,
    max_retries: int = 4,
) -> dict[str, Any]:
    """Stream ``qdrant_points.parquet`` and upsert idempotently into Qdrant."""
    t0 = time.perf_counter()
    target_collection = ensure_collection_and_indexes(
        client,
        schema_path=schema_path,
        collection_name=collection_name,
        recreate=recreate,
    )

    pf = pq.ParquetFile(parquet_path)
    total_rows = pf.metadata.num_rows
    target_total = min(total_rows, resume_offset + limit) if limit is not None else total_rows

    read_cols = [
        "point_id",
        "dense_vector",
        "sparse_indices",
        "sparse_values",
        *_PAYLOAD_COLUMNS,
    ]

    uploaded = 0
    seen = 0
    print(
        f"Uploading to Qdrant collection '{target_collection}' "
        f"(rows {resume_offset:,}..{target_total:,} of {total_rows:,}, batch_size={batch_size})...",
        flush=True,
    )

    for record_batch in pf.iter_batches(batch_size=batch_size, columns=read_cols):
        batch_len = record_batch.num_rows
        if seen + batch_len <= resume_offset:
            seen += batch_len
            continue

        rows = record_batch.to_pylist()
        if seen < resume_offset:
            rows = rows[resume_offset - seen :]
        seen += batch_len

        if limit is not None and uploaded + len(rows) > limit:
            rows = rows[: limit - uploaded]
        if not rows:
            break

        points = [_row_to_point_struct(r) for r in rows]

        for attempt in range(1, max_retries + 1):
            try:
                client.upsert(
                    collection_name=target_collection,
                    points=points,
                    wait=False,
                )
                break
            except Exception as exc:
                if attempt == max_retries:
                    raise
                sleep_s = 2 ** attempt
                print(
                    f"  [retry {attempt}/{max_retries}] upsert failed ({exc}); sleeping {sleep_s}s...",
                    flush=True,
                )
                time.sleep(sleep_s)

        uploaded += len(points)
        if uploaded % (batch_size * 20) == 0 or uploaded == (target_total - resume_offset):
            elapsed = time.perf_counter() - t0
            rate = uploaded / elapsed if elapsed > 0 else 0.0
            print(
                f"  -> uploaded {uploaded:,} / {target_total - resume_offset:,} points "
                f"({elapsed:.1f}s, {rate:,.0f} pts/s)",
                flush=True,
            )

        if limit is not None and uploaded >= limit:
            break

    # Verify final count on server
    info = client.get_collection(target_collection)
    elapsed = round(time.perf_counter() - t0, 2)
    summary = {
        "collection_name": target_collection,
        "points_uploaded_this_run": uploaded,
        "collection_points_count": info.points_count,
        "collection_status": str(info.status),
        "elapsed_seconds": elapsed,
    }
    print(
        f"DONE in {elapsed}s: uploaded {uploaded:,} points; "
        f"collection '{target_collection}' count={info.points_count:,} status={info.status}",
        flush=True,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload Section 4 Gold Parquet to Qdrant Cloud.")
    parser.add_argument("--parquet", type=Path, default=DEFAULT_PARQUET_PATH)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH)
    parser.add_argument("--collection", type=str, default=None)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--limit", type=int, default=None, help="Optional limit for smoke testing")
    parser.add_argument("--resume-offset", type=int, default=0)
    parser.add_argument("--recreate", action="store_true")
    parser.add_argument("--prefer-grpc", action="store_true")
    args = parser.parse_args()

    load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
    collection = args.collection or os.environ.get("QDRANT_COLLECTION") or None
    client = load_qdrant_client(prefer_grpc=args.prefer_grpc)
    upload_parquet_to_qdrant(
        client,
        parquet_path=args.parquet,
        schema_path=args.schema,
        collection_name=collection,
        batch_size=args.batch_size,
        limit=args.limit,
        resume_offset=args.resume_offset,
        recreate=args.recreate,
    )


if __name__ == "__main__":
    main()
