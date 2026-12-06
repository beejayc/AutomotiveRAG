"""Tests for Section 3.4: Fan-in Deduplication (Unit + Real Rawdata Verification)."""

from __future__ import annotations

import re

import pytest

from ingestion.config import DEFAULT_RAWDATA_DIR
from ingestion.dedup import (
    build_tsb_pdf_url,
    deduplicate_complaints,
    deduplicate_investigations,
    deduplicate_recalls,
    deduplicate_tsbs,
)
from ingestion.parsers import (
    parse_complaints,
    parse_investigations,
    parse_recalls,
    parse_tsbs,
)


# ---------------------------------------------------------------------------
# Unit tests: Complaints, Recalls, TSBs, Investigations Fan-in Dedup
# ---------------------------------------------------------------------------


def test_deduplicate_complaints_filters_prod_type_and_groups_by_odino() -> None:
    rows = [
        {
            "cmpl_id": "1633421",
            "odino": "11292384",
            "prod_type": "V",
            "make_raw": "Honda (American Honda Motor Co.)",
            "model_raw": "CRV",
            "model_year": 2022,
            "comp_desc": "SERVICE BRAKES",
            "crash": False,
            "fire": False,
            "injured": 0,
            "deaths": 0,
            "medical_attn": False,
            "vehicles_towed": True,
            "state_of_incident": "PA",
            "vehicle_operator": None,
            "event_date_iso": "2024-01-10",
            "event_date_int": 20240110,
            "miles": 25000,
            "mileage_valid": True,
            "mileage_is_zero": False,
            "cdescr": "Short text",
        },
        {
            "cmpl_id": "1633422",
            "odino": "11292384",
            "prod_type": "V",
            "make_raw": "HONDA",
            "model_raw": "CR-V",
            "model_year": 2022,
            "comp_desc": "FORWARD COLLISION AVOIDANCE: WARNINGS",
            "crash": True,
            "fire": False,
            "injured": 1,
            "deaths": 0,
            "medical_attn": True,
            "vehicles_towed": False,
            "state_of_incident": "PA",
            "vehicle_operator": None,
            "event_date_iso": "2024-01-10",
            "event_date_int": 20240110,
            "miles": None,
            "mileage_valid": False,
            "mileage_is_zero": False,
            "cdescr": "Longer complaint narrative describing brake failure and warning lights.",
        },
        # Tire row sharing the same ODINO MUST be dropped before grouping
        {
            "cmpl_id": "1633423",
            "odino": "11292384",
            "prod_type": "T",
            "make_raw": "MICHELIN",
            "model_raw": "DEFENDER",
            "model_year": 2022,
            "comp_desc": "TIRES",
            "crash": False,
            "fire": True,
        },
    ]

    deduped, stats = deduplicate_complaints(rows)
    assert stats.input_rows == 3
    assert stats.dropped_non_vehicle == 1
    assert stats.output_records == 1

    rec = deduped[0]
    assert rec["odino"] == "11292384"
    assert rec["cmpl_ids"] == ["1633421", "1633422"]
    assert rec["vehicle_key"] == "HONDA|CR-V|2022"
    assert rec["component_ids"] == [
        "FORWARD_COLLISION_AVOIDANCE__WARNINGS",
        "SERVICE_BRAKES",
    ]
    assert rec["component_l1s"] == ["FORWARD COLLISION AVOIDANCE", "SERVICE BRAKES"]
    assert rec["crash"] is True
    assert rec["fire"] is False  # Tire row's fire=True was dropped before dedup!
    assert rec["injured"] == 1
    assert rec["medical_attn"] is True
    assert rec["vehicles_towed"] is True
    assert rec["mileage_valid"] is True
    assert rec["miles"] == 25000
    assert "Longer complaint narrative" in rec["cdescr"]


def test_deduplicate_recalls_filters_rcltype_and_aggregates_arrays() -> None:
    rows = [
        {
            "record_id": 1001,
            "campno": "24V031000",
            "rcl_type_cd": "V",
            "make_raw": "FORD MOTOR COMPANY",
            "model_raw": "F150",
            "model_year": 2022,
            "comp_name": "SERVICE BRAKES: HYDRAULIC",
            "mfr_comp_ptno": "ML3Z-2B120-A",
            "mfg_camp_no": "24S05",
            "pot_aff": 15000,
            "do_not_drive": False,
            "park_outside": True,
            "rcdate_iso": "2024-01-20",
            "rcdate_int": 20240120,
            "desc_defect": "Rear axle bolt may fatigue.",
            "corrective_action": "Dealers will replace the rear axle hub assembly.",
        },
        {
            "record_id": 1002,
            "campno": "24V031000",
            "rcl_type_cd": "V",
            "make_raw": "FORD",
            "model_raw": "F-150",
            "model_year": 2023,
            "comp_name": "POWER TRAIN: AXLE ASSEMBLY",
            "mfr_comp_ptno": "ML3Z-2B120-B",
            "mfg_camp_no": "24S05",
            "pot_aff": 25000,
            "do_not_drive": True,
            "park_outside": False,
            "rcdate_iso": "2024-01-20",
            "rcdate_int": 20240120,
            "desc_defect": "Rear axle bolt may fatigue and break.",
        },
        # Equipment row dropped before dedup
        {
            "record_id": 1003,
            "campno": "24E001000",
            "rcl_type_cd": "E",
            "make_raw": "FORD",
            "model_raw": "PART",
            "model_year": 2023,
        },
    ]

    deduped, stats = deduplicate_recalls(rows)
    assert stats.input_rows == 3
    assert stats.dropped_non_vehicle == 1
    assert stats.output_records == 1

    rec = deduped[0]
    assert rec["campaign_id"] == "24V-031"
    assert rec["campaign_id_9"] == "24V031000"
    assert rec["affected_vehicle_keys"] == ["FORD|F-150|2022", "FORD|F-150|2023"]
    assert rec["makes"] == ["FORD"]
    assert rec["models"] == ["F-150"]
    assert rec["years"] == [2022, 2023]
    assert rec["component_ids"] == [
        "POWER_TRAIN__AXLE_ASSEMBLY",
        "SERVICE_BRAKES__HYDRAULIC",
    ]
    assert rec["mfr_part_numbers"] == ["ML3Z-2B120-A", "ML3Z-2B120-B"]
    assert rec["mfg_campaign_numbers"] == ["24S05"]
    assert rec["units_affected"] == 25000
    assert rec["do_not_drive"] is True
    assert rec["park_outside"] is True


def test_deduplicate_tsbs_groups_by_nhtsa_id_and_computes_pdf_url() -> None:
    assert (
        build_tsb_pdf_url("11011217", "2024-12-04")
        == "https://static.nhtsa.gov/odi/tsbs/2024/MC-11011217-0001.pdf"
    )

    rows = [
        {
            "nhtsa_id": "11011217",
            "tsb_doc_id": "PI2106_OWNR_301",
            "comm_type": "Service Campaign",
            "date_added_iso": "2024-12-04",
            "date_added_int": 20241204,
            "mfr_comm_date_iso": "2024-12-02",
            "mfr_comm_date_int": 20241202,
            "mfr_campaign_sw_id": "PI2106",
            "make_raw": "KIA",
            "model_raw": "FORTE",
            "model_year": 2018,
            "comp_name": "ENGINE",
            "summary": "Product improvement campaign for engine knock sensor.",
        },
        {
            "nhtsa_id": "11011217",
            "tsb_doc_id": "PI2106_OWNR_301",
            "comm_type": "Service Campaign",
            "date_added_iso": "2024-12-04",
            "date_added_int": 20241204,
            "mfr_comm_date_iso": "2024-12-02",
            "mfr_comm_date_int": 20241202,
            "mfr_campaign_sw_id": "PI2106",
            "make_raw": "HYUNDAI",
            "model_raw": "ELANTRA",
            "model_year": 2019,
            "comp_name": "ENGINE",
            "summary": "Product improvement campaign for engine knock sensor.",
        },
    ]

    deduped, stats = deduplicate_tsbs(rows)
    assert stats.input_rows == 2
    assert stats.output_records == 1
    assert stats.fan_in_ratio == 2.0

    rec = deduped[0]
    assert rec["nhtsa_id"] == "11011217"
    assert rec["makes"] == ["HYUNDAI", "KIA"]
    assert rec["affected_vehicle_keys"] == ["HYUNDAI|ELANTRA|2019", "KIA|FORTE|2018"]
    assert rec["pdf_url"] == "https://static.nhtsa.gov/odi/tsbs/2024/MC-11011217-0001.pdf"


def test_deduplicate_investigations_normalizes_linked_campaigns() -> None:
    rows = [
        {
            "action_number": "PE24001",
            "make_raw": "FORD",
            "model_raw": "F150",
            "model_year": 2021,
            "comp_name": "POWER TRAIN",
            "odate_iso": "2024-01-10",
            "odate_int": 20240110,
            "cdate_iso": None,
            "cdate_int": None,
            "campno": "24V031",  # 6-char
            "subject": "Unexpected downshift",
            "summary": "Investigation opened.",
        },
        {
            "action_number": "PE24001",
            "make_raw": "FORD",
            "model_raw": "F-150",
            "model_year": 2022,
            "comp_name": "POWER TRAIN: AUTOMATIC TRANSMISSION",
            "odate_iso": "2024-01-10",
            "odate_int": 20240110,
            "cdate_iso": "2024-06-15",
            "cdate_int": 20240615,
            "campno": "24V031000",  # 9-char duplicate of same campaign
            "subject": "Unexpected downshift",
            "summary": "Investigation closed following recall 24V-031.",
        },
    ]

    deduped, stats = deduplicate_investigations(rows)
    assert stats.output_records == 1
    rec = deduped[0]
    assert rec["action_number"] == "PE24001"
    assert rec["inv_type"] == "PE"
    assert rec["status"] == "CLOSED"
    assert rec["affected_vehicle_keys"] == ["FORD|F-150|2021", "FORD|F-150|2022"]
    assert rec["linked_campaign_ids"] == ["24V-031"]


# ---------------------------------------------------------------------------
# Real Rawdata Verification Tests (Section 3.4 Fan-in Ratios & Integrity)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip").is_file(),
    reason="Real recalls rawdata not present",
)
def test_real_recalls_fan_in_dedup() -> None:
    raw_rows, _ = parse_recalls(
        DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip",
        apply_scope_filter=True,
    )
    deduped, stats = deduplicate_recalls(raw_rows)
    assert stats.output_records > 1000
    assert stats.fan_in_ratio > 5.0
    assert len({r["campaign_id"] for r in deduped}) == len(deduped)
    assert all(len(r["affected_vehicle_keys"]) >= 1 for r in deduped)


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip").is_file(),
    reason="Real complaints rawdata not present",
)
def test_real_complaints_sample_fan_in_dedup() -> None:
    raw_rows, _ = parse_complaints(
        DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip",
        apply_scope_filter=True,
        max_rows=5000,
    )
    deduped, stats = deduplicate_complaints(raw_rows)
    assert stats.output_records > 500
    assert stats.fan_in_ratio > 1.1
    assert len({r["odino"] for r in deduped}) == len(deduped)
    assert any(len(r["cmpl_ids"]) > 1 for r in deduped)


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "tsbs" / "TSBS_RECEIVED_2025-2026.zip").is_file(),
    reason="Real TSBs rawdata not present",
)
def test_real_tsbs_sample_fan_in_dedup() -> None:
    raw_rows, _ = parse_tsbs(
        DEFAULT_RAWDATA_DIR / "tsbs" / "TSBS_RECEIVED_2025-2026.zip",
        apply_scope_filter=True,
        max_rows=10000,
    )
    deduped, stats = deduplicate_tsbs(raw_rows)
    assert stats.output_records >= 50
    assert stats.fan_in_ratio > 5.0
    assert len({r["nhtsa_id"] for r in deduped}) == len(deduped)
    pdf_re = re.compile(r"^https://static\.nhtsa\.gov/odi/tsbs/\d{4}/MC-\d+-0001\.pdf$")
    assert all(r["pdf_url"] is None or pdf_re.match(r["pdf_url"]) for r in deduped)


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip").is_file(),
    reason="Real investigations rawdata not present",
)
def test_real_investigations_fan_in_dedup() -> None:
    raw_rows, _ = parse_investigations(
        DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip",
        apply_scope_filter=True,
    )
    deduped, stats = deduplicate_investigations(raw_rows)
    assert stats.output_records >= 100
    assert stats.fan_in_ratio > 5.0
    assert len({r["action_number"] for r in deduped}) == len(deduped)
    camp_re = re.compile(r"^\d{2}[VECT]-\d{3}$")
    for r in deduped:
        for cid in r["linked_campaign_ids"]:
            assert camp_re.match(cid), f"Unnormalized campaign_id: {cid}"
