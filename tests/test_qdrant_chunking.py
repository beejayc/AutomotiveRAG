"""Tests for Sections 4.1 (Qdrant Collection Design) & 4.2 (Doc-Type Chunking & Headers)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingestion.chunking import (
    chunk_complaint,
    chunk_dtc,
    chunk_investigation,
    chunk_recall,
    chunk_tsb,
    estimate_tokens,
)
from ingestion.config import DEFAULT_RAWDATA_DIR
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
from ingestion.qdrant_collection import (
    COLLECTION_NAME,
    DOC_TYPE_AUTHORITY_MAP,
    build_collection_schema,
    emit_collection_schema,
    get_source_authority,
)
from ingestion.text_cleaning import clean_complaint_records


# ---------------------------------------------------------------------------
# Section 4.1 Tests: Unified Collection Design & Schema
# ---------------------------------------------------------------------------


def test_collection_schema_and_authority_mapping(tmp_path: Path) -> None:
    assert COLLECTION_NAME == "automotive_safety_v1"
    assert get_source_authority("recall") == "official_safety"
    assert get_source_authority("investigation") == "official_safety"
    assert get_source_authority("tsb") == "dealer_bulletin"
    assert get_source_authority("complaint") == "owner_report"
    assert get_source_authority("dtc") == "diagnostic_ref"

    with pytest.raises(ValueError):
        get_source_authority("unknown_type")

    schema = build_collection_schema()
    assert schema["collection_name"] == "automotive_safety_v1"
    assert schema["vectors"]["dense"]["distance"] == "Cosine"
    assert schema["vectors"]["dense"]["quantization_config"]["scalar"]["type"] == "int8"
    assert schema["vectors"]["dense"]["quantization_config"]["scalar"]["always_ram"] is True
    assert schema["sparse_vectors"]["sparse"]["modifier"] == "idf"

    indexed_fields = {idx["field_name"]: idx for idx in schema["payload_indexes"]}
    for required in (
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
    ):
        assert required in indexed_fields

    out_path = emit_collection_schema(tmp_path / "collection_schema.json")
    loaded = json.loads(out_path.read_text(encoding="utf-8"))
    assert loaded["collection_name"] == "automotive_safety_v1"
    assert loaded["doc_type_authority_map"] == DOC_TYPE_AUTHORITY_MAP


# ---------------------------------------------------------------------------
# Section 4.2 Unit Tests: All 5 Document Types
# ---------------------------------------------------------------------------


def test_chunk_recall_atomic_and_semantic_split() -> None:
    short_rec = {
        "campaign_id": "24V-031",
        "makes": ["FORD"],
        "models": ["F-150"],
        "years": [2022, 2023],
        "affected_vehicle_keys": ["FORD|F-150|2022", "FORD|F-150|2023"],
        "component_l1s": ["POWER TRAIN"],
        "component_ids": ["POWER_TRAIN__AXLE_ASSEMBLY"],
        "do_not_drive": False,
        "park_outside": False,
        "report_date_int": 20240120,
        "desc_defect": "Rear axle hub bolt may fatigue and break.",
        "consequence_defect": "Loss of drive power or rollaway risk.",
        "corrective_action": "Dealers will replace the rear axle hub assembly free of charge.",
    }
    atomic = chunk_recall(short_rec)
    assert len(atomic) == 1
    assert atomic[0].chunk_kind == "atomic"
    assert atomic[0].source_authority == "official_safety"
    assert atomic[0].header == "[RECALL 24V-031 | FORD F-150 (2022-2023) | POWER TRAIN]"
    assert "DO NOT DRIVE" not in atomic[0].header

    # Long recall (> 600 tokens) with DND + Park Outside flags -> 2 semantic chunks
    long_defect = " ".join(
        [f"Detailed engineering defect sentence number {i} describing high-voltage battery thermal runaway risk." for i in range(45)]
    )
    long_remedy = " ".join(
        [f"Official dealer remedy step {i} instructing technicians to inspect and replace the battery pack module." for i in range(20)]
    )
    long_rec = {
        **short_rec,
        "campaign_id": "25V-102",
        "do_not_drive": True,
        "park_outside": True,
        "desc_defect": long_defect,
        "corrective_action": long_remedy,
    }
    split_chunks = chunk_recall(long_rec, max_tokens=600)
    assert len(split_chunks) == 2
    assert split_chunks[0].chunk_kind == "defect_consequence"
    assert split_chunks[1].chunk_kind == "official_remedy"
    assert split_chunks[0].parent_id == split_chunks[1].parent_id == "25V-102"
    assert "DO NOT DRIVE / PARK OUTSIDE" in split_chunks[0].header
    assert split_chunks[0].header == split_chunks[1].header
    # Official remedy must be intact (never split mid-sentence)
    assert long_remedy in split_chunks[1].body


def test_chunk_tsb_atomic_and_overlap_window() -> None:
    short_tsb = {
        "nhtsa_id": "11011217",
        "tsb_doc_id": "PI2106_OWNR_301",
        "comm_type": "Service Campaign",
        "makes": ["KIA"],
        "models": ["FORTE"],
        "years": [2018],
        "affected_vehicle_keys": ["KIA|FORTE|2018"],
        "component_l1s": ["ENGINE"],
        "component_ids": ["ENGINE"],
        "date_added_int": 20241204,
        "pdf_url": "https://static.nhtsa.gov/odi/tsbs/2024/MC-11011217-0001.pdf",
        "summary": "Update ECU software to improve knock sensor detection.",
    }
    atomic = chunk_tsb(short_tsb)
    assert len(atomic) == 1
    assert atomic[0].chunk_kind == "atomic"
    assert atomic[0].source_authority == "dealer_bulletin"
    assert atomic[0].header == "[TSB #11011217 | Doc PI2106_OWNR_301 | Service Campaign | KIA FORTE (2018) | ENGINE]"

    # Long TSB (> 600 tokens) -> sentence-boundary overlap split with repeated header
    long_summary = " ".join(
        [f"Diagnostic procedure step {i} verifies CAN bus voltage across the powertrain harness connector." for i in range(70)]
    )
    windows = chunk_tsb({**short_tsb, "summary": long_summary}, max_tokens=600, overlap_tokens=80)
    assert len(windows) >= 2
    assert all(w.chunk_kind == "window" for w in windows)
    assert all(w.header == windows[0].header for w in windows)
    assert all(w.body.endswith(".") for w in windows)
    # Overlap check: last sentence of chunk 0 appears at start of chunk 1
    last_sent_c0 = windows[0].body.split(". ")[-1]
    assert last_sent_c0 in windows[1].body


def test_chunk_complaint_header_mileage_omission() -> None:
    base = {
        "odino": "11633472",
        "make": "TOYOTA",
        "model": "CAMRY",
        "model_year": 2023,
        "vehicle_key": "TOYOTA|CAMRY|2023",
        "component_l1s": ["SERVICE BRAKES"],
        "component_ids": ["SERVICE_BRAKES"],
        "crash": True,
        "fire": False,
        "event_date_int": 20250110,
        "cdescr": "Brake pedal went to the floor at an intersection.",
    }
    # Valid mileage -> included in header
    c_with = chunk_complaint({**base, "miles": 42150, "mileage_valid": True})
    assert len(c_with) == 1
    assert c_with[0].source_authority == "owner_report"
    assert c_with[0].header == "[COMPLAINT #11633472 | 2023 TOYOTA CAMRY | SERVICE BRAKES | Crash:Y Fire:N | 42,150 mi]"

    # Null / invalid mileage -> strictly omitted from header
    c_null = chunk_complaint({**base, "miles": None, "mileage_valid": False})
    assert len(c_null) == 1
    assert c_null[0].header == "[COMPLAINT #11633472 | 2023 TOYOTA CAMRY | SERVICE BRAKES | Crash:Y Fire:N]"
    assert " mi]" not in c_null[0].header


def test_chunk_investigation_header_and_overlap() -> None:
    inv = {
        "action_number": "PE24001",
        "inv_type": "PE",
        "status": "CLOSED",
        "open_date_int": 20240110,
        "makes": ["FORD"],
        "models": ["F-150"],
        "years": [2021, 2022],
        "affected_vehicle_keys": ["FORD|F-150|2021", "FORD|F-150|2022"],
        "component_l1s": ["POWER TRAIN"],
        "component_ids": ["POWER_TRAIN"],
        "linked_campaign_ids": ["24V-031"],
        "subject": "Unexpected transmission downshift",
        "summary": " ".join(
            [f"ODI engineering finding {i} analyzed field reports of unintended first-gear downshifts at highway speeds." for i in range(65)]
        ),
    }
    chunks = chunk_investigation(inv, max_tokens=600, overlap_tokens=80)
    assert len(chunks) >= 2
    assert chunks[0].source_authority == "official_safety"
    assert chunks[0].header == "[INVESTIGATION PE24001 (PE) | Status: CLOSED | Linked Recall: 24V-031]"
    assert all(c.header == chunks[0].header for c in chunks)
    assert all(c.parent_id == "PE24001" for c in chunks)


def test_chunk_dtc_atomic_card() -> None:
    dtc = {
        "code": "P0301",
        "title_en": "Cylinder 1 Misfire Detected",
        "description_en": "The ECM detected an ignition misfire on cylinder 1.",
        "affected_components": [{"en": "Ignition Coil"}, {"en": "Spark Plug"}],
        "symptoms": [{"en": "Rough idle"}, {"en": "Check Engine Light"}],
        "common_causes": [{"en": "Worn spark plug"}, {"en": "Faulty ignition coil"}],
        "related_codes": ["P0300", "P0302"],
    }
    cards = chunk_dtc(
        dtc,
        mapped_component_l1s=["ENGINE"],
        mapped_component_ids=["ENGINE"],
    )
    assert len(cards) == 1
    card = cards[0]
    assert card.source_authority == "diagnostic_ref"
    assert card.chunk_kind == "atomic"
    assert card.header == "[DTC P0301 | Powertrain / Ignition-Misfire | Mapped Component: ENGINE]"
    assert "Cylinder 1 Misfire Detected" in card.body
    assert "Ignition Coil, Spark Plug" in card.body
    assert card.dtc_codes == ["P0301", "P0300", "P0302"]


# ---------------------------------------------------------------------------
# Real Rawdata Integration Tests across All 5 Document Types
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip").is_file(),
    reason="Real recalls rawdata not present",
)
def test_real_all_5_doc_types_chunking() -> None:
    # 1. Recalls (full in-scope)
    r_rows, _ = parse_recalls(DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip", apply_scope_filter=True)
    r_ded, _ = deduplicate_recalls(r_rows)
    r_chunks = [c for rec in r_ded for c in chunk_recall(rec)]
    assert len(r_chunks) >= len(r_ded)
    assert any(c.chunk_kind == "atomic" for c in r_chunks)
    assert all(c.source_authority == "official_safety" for c in r_chunks)
    assert all(c.header.startswith("[RECALL ") for c in r_chunks)

    # 2. TSBs (sample 10k)
    t_rows, _ = parse_tsbs(DEFAULT_RAWDATA_DIR / "tsbs" / "TSBS_RECEIVED_2025-2026.zip", apply_scope_filter=True, max_rows=10000)
    t_ded, _ = deduplicate_tsbs(t_rows)
    t_chunks = [c for rec in t_ded for c in chunk_tsb(rec)]
    assert len(t_chunks) >= len(t_ded)
    assert all(c.header.startswith("[TSB #") for c in t_chunks)

    # 3. Complaints (sample 5k -> dedup -> clean -> chunk)
    c_rows, _ = parse_complaints(DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip", apply_scope_filter=True, max_rows=5000)
    c_ded, _ = deduplicate_complaints(c_rows)
    c_clean, _ = clean_complaint_records(c_ded, ner_backend="auto")
    c_chunks = [c for rec in c_clean for c in chunk_complaint(rec)]
    assert len(c_chunks) == len(c_clean)
    # Verify mileage omission on majority of complaints
    omitted = sum(1 for c in c_chunks if " mi]" not in c.header)
    assert omitted / len(c_chunks) > 0.70

    # 4. Investigations (full in-scope)
    i_rows, _ = parse_investigations(DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip", apply_scope_filter=True)
    i_ded, _ = deduplicate_investigations(i_rows)
    i_chunks = [c for rec in i_ded for c in chunk_investigation(rec)]
    assert len(i_chunks) > len(i_ded)  # Long investigation summaries trigger overlap windowing
    assert any(c.chunk_kind == "window" for c in i_chunks)
    assert all(c.header.startswith("[INVESTIGATION ") for c in i_chunks)

    # 5. OBDex DTCs (sample 500)
    d_rows, _ = parse_obdex_dtcs(DEFAULT_RAWDATA_DIR / "dtc" / "obdex_generic.min.json", max_rows=500)
    d_chunks = [c for rec in d_rows for c in chunk_dtc(rec)]
    assert len(d_chunks) == 500
    assert all(c.header.startswith("[DTC ") and c.token_estimate > 0 for c in d_chunks)
