"""Tests for Sections 4.3 (Dual-Vector BM25 Enrichment), 4.4 (Point IDs & Parquet), and 4.5 (RAM Sizing)."""

from __future__ import annotations

import uuid
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ingestion.chunking import (
    chunk_complaint,
    chunk_dtc,
    chunk_investigation,
    chunk_recall,
    chunk_tsb,
)
from ingestion.config import (
    DEFAULT_DENSE_MODEL_FASTEMBED,
    DEFAULT_DENSE_MODEL_GEMINI,
    DEFAULT_RAWDATA_DIR,
    DEFAULT_SPARSE_MODEL,
    EmbeddingConfig,
)
from ingestion.dedup import (
    deduplicate_complaints,
    deduplicate_investigations,
    deduplicate_recalls,
    deduplicate_tsbs,
)
from ingestion.parsers import (
    parse_complaints,
    parse_investigations,
    parse_obdex_dtcs,
    parse_recalls,
    parse_tsbs,
)
from ingestion.text_cleaning import audit_zero_pii_leakage, clean_complaint_records
from ingestion.vectorization import (
    build_qdrant_points,
    build_text_sparse,
    estimate_qdrant_ram_mb,
    expand_action_number_variants,
    extract_dtc_codes_from_text,
    extract_recall_ids_from_text,
    filter_complaints_for_qdrant,
    make_point_id,
    write_qdrant_points_parquet,
)


# ---------------------------------------------------------------------------
# Unit tests: EmbeddingConfig, BM25 Exact-Token Enrichment & Point IDs
# ---------------------------------------------------------------------------


def test_embedding_config_defaults_and_gemini_switch() -> None:
    default_cfg = EmbeddingConfig()
    assert default_cfg.dense_provider == "fastembed"
    assert default_cfg.dense_model == DEFAULT_DENSE_MODEL_FASTEMBED == "BAAI/bge-base-en-v1.5"
    assert default_cfg.dense_dim == 768
    assert default_cfg.sparse_provider == "fastembed"
    assert default_cfg.sparse_model == DEFAULT_SPARSE_MODEL == "Qdrant/bm25"

    deploy_cfg = EmbeddingConfig.for_gemini_deployment()
    assert deploy_cfg.dense_provider == "gemini"
    assert deploy_cfg.dense_model == DEFAULT_DENSE_MODEL_GEMINI == "gemini-embedding-001"
    assert deploy_cfg.dense_dim == 768


def test_bm25_exact_token_enrichment_all_5_doc_types() -> None:
    # 1. Recall
    r_chunk = chunk_recall(
        {
            "campaign_id": "24V-031",
            "makes": ["FORD"],
            "models": ["F-150"],
            "years": [2022],
            "affected_vehicle_keys": ["FORD|F-150|2022"],
            "component_l1s": ["POWER TRAIN"],
            "component_ids": ["POWER_TRAIN"],
            "desc_defect": "Axle bolt fatigue.",
            "corrective_action": "Replace axle hub.",
        }
    )[0]
    r_sparse, r_cids, _ = build_text_sparse(
        r_chunk,
        {
            "mfg_campaign_numbers": ["24S05"],
            "mfr_part_numbers": ["ML3Z-2B120-A"],
            "fmvss": "108",
        },
    )
    for tok in ("24V-031", "24V031000", "24S05", "ML3Z-2B120-A", "FMVSS 108"):
        assert tok in r_sparse
    assert r_cids == ["24V-031"]

    # 2. TSB
    t_chunk = chunk_tsb(
        {
            "nhtsa_id": "11011217",
            "tsb_doc_id": "PI2106_OWNR_301",
            "comm_type": "Service Campaign",
            "makes": ["KIA"],
            "models": ["FORTE"],
            "years": [2018],
            "affected_vehicle_keys": ["KIA|FORTE|2018"],
            "component_l1s": ["ENGINE"],
            "component_ids": ["ENGINE"],
            "summary": "Update ECU software.",
        }
    )[0]
    t_sparse, _, _ = build_text_sparse(
        t_chunk,
        {"tsb_doc_id": "PI2106_OWNR_301", "mfr_campaign_sw_id": "PI2106"},
    )
    for tok in ("11011217", "PI2106_OWNR_301", "PI2106"):
        assert tok in t_sparse

    # 3. Investigation
    assert expand_action_number_variants("PE24001") == ["PE24001", "PE24-001"]
    i_chunk = chunk_investigation(
        {
            "action_number": "PE24001",
            "inv_type": "PE",
            "status": "CLOSED",
            "makes": ["FORD"],
            "models": ["F-150"],
            "years": [2022],
            "affected_vehicle_keys": ["FORD|F-150|2022"],
            "component_l1s": ["POWER TRAIN"],
            "component_ids": ["POWER_TRAIN"],
            "linked_campaign_ids": ["24V-031"],
            "summary": "Downshift investigation.",
        }
    )[0]
    i_sparse, i_cids, _ = build_text_sparse(i_chunk)
    for tok in ("PE24001", "PE24-001", "24V-031", "24V031000"):
        assert tok in i_sparse
    assert i_cids == ["24V-031"]

    # 4. Complaint (extracts DTCs & Recall IDs from CDESCR)
    c_chunk = chunk_complaint(
        {
            "odino": "11633472",
            "make": "FORD",
            "model": "F-150",
            "model_year": 2022,
            "vehicle_key": "FORD|F-150|2022",
            "component_l1s": ["ENGINE"],
            "component_ids": ["ENGINE"],
            "crash": False,
            "fire": False,
            "cdescr": "OBD scanner read P0301 and U0100. Dealer mentioned recall 24V031.",
        }
    )[0]
    c_sparse, c_cids, c_dtcs = build_text_sparse(c_chunk)
    assert c_dtcs == ["P0301", "U0100"]
    assert c_cids == ["24V-031"]
    for tok in ("P0301", "U0100", "24V-031", "24V031000"):
        assert tok in c_sparse

    # 5. DTC
    d_chunk = chunk_dtc(
        {
            "code": "P0301",
            "title_en": "Cylinder 1 Misfire",
            "related_codes": ["P0300", "P0302"],
        }
    )[0]
    d_sparse, _, d_dtcs = build_text_sparse(d_chunk)
    assert d_dtcs == ["P0300", "P0301", "P0302"]
    for tok in ("P0301", "P0300", "P0302"):
        assert tok in d_sparse


def test_deterministic_point_id_and_volume_filter_and_ram_sizing() -> None:
    pid1 = make_point_id("recall", "24V-031", 0)
    pid2 = make_point_id("recall", "24V-031", 0)
    pid3 = make_point_id("recall", "24V-031", 1)
    assert pid1 == pid2
    assert pid1 != pid3
    assert pid1 == str(uuid.uuid5(uuid.NAMESPACE_DNS, "recall:24V-031:0"))

    complaints = [
        {"odino": "1", "crash": True, "fire": False, "injured": 0, "deaths": 0, "ldate_int": 20210501},
        {"odino": "2", "crash": False, "fire": False, "injured": 0, "deaths": 0, "ldate_int": 20210501},
        {"odino": "3", "crash": False, "fire": False, "injured": 0, "deaths": 0, "ldate_int": 20240201},
    ]
    kept = filter_complaints_for_qdrant(complaints)
    assert [r["odino"] for r in kept] == ["1", "3"]

    # Section 4.5 sizing check: 120k pts @ 768-dim int8 -> ~328 MB (within 750 MB gate)
    est_120k = estimate_qdrant_ram_mb(120_000, dense_dim=768, quantized_int8=True)
    assert 290.0 <= est_120k.total_mb <= 375.0
    assert est_120k.within_free_tier_budget is True

    # Over-budget check
    est_huge = estimate_qdrant_ram_mb(350_000, dense_dim=768, quantized_int8=True)
    assert est_huge.within_free_tier_budget is False


# ---------------------------------------------------------------------------
# End-to-End Real Rawdata -> qdrant_points.parquet Integration Test
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip").is_file(),
    reason="Real rawdata not present",
)
def test_real_end_to_end_qdrant_points_parquet(tmp_path: Path) -> None:
    chunks = []
    meta_by_key: dict[tuple[str, str], dict] = {}

    # Sample from all 5 real datasets
    r_rows, _ = parse_recalls(DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip", apply_scope_filter=True)
    r_ded, _ = deduplicate_recalls(r_rows)
    for rec in r_ded[:50]:
        meta_by_key[("recall", rec["campaign_id"])] = rec
        chunks.extend(chunk_recall(rec))

    t_rows, _ = parse_tsbs(DEFAULT_RAWDATA_DIR / "tsbs" / "TSBS_RECEIVED_2025-2026.zip", apply_scope_filter=True, max_rows=3000)
    t_ded, _ = deduplicate_tsbs(t_rows)
    for rec in t_ded[:50]:
        meta_by_key[("tsb", rec["nhtsa_id"])] = rec
        chunks.extend(chunk_tsb(rec))

    c_rows, _ = parse_complaints(DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip", apply_scope_filter=True, max_rows=2000)
    c_ded, _ = deduplicate_complaints(c_rows)
    c_filtered = filter_complaints_for_qdrant(c_ded)
    c_clean, _ = clean_complaint_records(c_filtered[:100], ner_backend="auto")
    for rec in c_clean:
        chunks.extend(chunk_complaint(rec))

    i_rows, _ = parse_investigations(DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip", apply_scope_filter=True)
    i_ded, _ = deduplicate_investigations(i_rows)
    for rec in i_ded[:30]:
        chunks.extend(chunk_investigation(rec))

    d_rows, _ = parse_obdex_dtcs(DEFAULT_RAWDATA_DIR / "dtc" / "obdex_generic.min.json", max_rows=50)
    for rec in d_rows:
        chunks.extend(chunk_dtc(rec))

    test_cfg = EmbeddingConfig(dense_provider="mock", sparse_provider="lexical", dense_dim=768)
    points = build_qdrant_points(
        chunks,
        source_meta_by_key=meta_by_key,
        embedding_config=test_cfg,
        compute_vectors=True,
    )

    assert len(points) == len(chunks)
    # 100% unique deterministic point IDs
    assert len({p["point_id"] for p in points}) == len(points)
    # All 5 doc types present
    assert {p["doc_type"] for p in points} == {"recall", "tsb", "complaint", "investigation", "dtc"}
    # Every point has 768-dim dense vector + non-empty sparse vector
    for p in points:
        assert len(p["dense_vector"]) == 768
        assert len(p["sparse_indices"]) > 0
        assert len(p["sparse_indices"]) == len(p["sparse_values"])

    # Zero PII leakage across text, text_dense, text_sparse (§7 Gate 1)
    complaint_pts = [p for p in points if p["doc_type"] == "complaint"]
    assert audit_zero_pii_leakage(p["text"] for p in complaint_pts) == {}
    assert audit_zero_pii_leakage(p["text_sparse"] for p in complaint_pts) == {}

    # Parquet round-trip
    pq_path = write_qdrant_points_parquet(points, tmp_path / "qdrant_points.parquet")
    table = pq.read_table(pq_path)
    assert table.num_rows == len(points)
    assert "dense_vector" in table.column_names
    assert "sparse_indices" in table.column_names
