"""Tests for the Qdrant Cloud uploader using in-memory QdrantClient."""

from __future__ import annotations

import pytest
from qdrant_client import QdrantClient, models

from ingestion.upload_qdrant import (
    DEFAULT_PARQUET_PATH,
    DEFAULT_SCHEMA_PATH,
    upload_parquet_to_qdrant,
)


@pytest.mark.skipif(
    not DEFAULT_PARQUET_PATH.is_file() or not DEFAULT_SCHEMA_PATH.is_file(),
    reason="Full Section 4 Gold artifacts not present",
)
def test_upload_qdrant_in_memory_idempotent_and_queryable() -> None:
    client = QdrantClient(":memory:")

    # Upload first 50 real points from qdrant_points.parquet
    res1 = upload_parquet_to_qdrant(
        client,
        parquet_path=DEFAULT_PARQUET_PATH,
        schema_path=DEFAULT_SCHEMA_PATH,
        batch_size=25,
        limit=50,
    )
    assert res1["collection_name"] == "automotive_safety_v1"
    assert res1["points_uploaded_this_run"] == 50
    assert res1["collection_points_count"] == 50

    # Re-upload the exact same 50 points -> must remain 50 (100% idempotent)
    res2 = upload_parquet_to_qdrant(
        client,
        parquet_path=DEFAULT_PARQUET_PATH,
        schema_path=DEFAULT_SCHEMA_PATH,
        batch_size=25,
        limit=50,
    )
    assert res2["collection_points_count"] == 50

    # Verify payload filtering on source_authority == "official_safety" works
    pts, _ = client.scroll(
        collection_name="automotive_safety_v1",
        scroll_filter=models.Filter(
            must=[
                models.FieldCondition(
                    key="source_authority",
                    match=models.MatchValue(value="official_safety"),
                )
            ]
        ),
        limit=5,
    )
    assert len(pts) == 5
    assert all(p.payload["doc_type"] == "recall" for p in pts)
