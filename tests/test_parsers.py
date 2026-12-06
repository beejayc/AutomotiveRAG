"""Tests for Section 3.2: Strict Parsing, Type Coercion & Product-Type Filtering."""

from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ingestion.config import DEFAULT_RAWDATA_DIR, MODEL_YEAR_MAX, MODEL_YEAR_MIN, TARGET_OEMS
from ingestion.parsers import (
    ColumnCountError,
    MileageInfo,
    iter_nhtsa_tsv,
    parse_bool_yn,
    parse_complaints,
    parse_epa_vehicles,
    parse_event_date,
    parse_investigations,
    parse_mileage,
    parse_model_year,
    parse_obdex_dtcs,
    parse_recall_quarterly_reports,
    parse_recalls,
    parse_tsbs,
    parse_yyyymmdd,
    write_records_parquet,
)
from ingestion.schemas import (
    CMPL_COL_COUNT,
    CMPL_COLUMNS,
    COMPLAINT_ARROW_SCHEMA,
    INV_COL_COUNT,
    INVESTIGATION_ARROW_SCHEMA,
    RCL_COL_COUNT,
    RECALL_ARROW_SCHEMA,
    TSB_ARROW_SCHEMA,
    TSB_COL_COUNT,
)


# ---------------------------------------------------------------------------
# Unit tests: Type coercion helpers
# ---------------------------------------------------------------------------


def test_parse_yyyymmdd_valid_and_invalid() -> None:
    assert parse_yyyymmdd("20250430") == ("2025-04-30", 20250430)
    assert parse_yyyymmdd(" 20200101 ") == ("2020-01-01", 20200101)
    assert parse_yyyymmdd("") == (None, None)
    assert parse_yyyymmdd(None) == (None, None)
    assert parse_yyyymmdd("00000000") == (None, None)
    assert parse_yyyymmdd("99999999") == (None, None)
    assert parse_yyyymmdd("20230230") == (None, None)  # invalid calendar date
    assert parse_yyyymmdd("202401") == (None, None)


def test_parse_event_date_fallback() -> None:
    assert parse_event_date("20240615", "20240701") == ("2024-06-15", 20240615)
    assert parse_event_date("", "20240701") == ("2024-07-01", 20240701)
    assert parse_event_date("99999999", "20240701") == ("2024-07-01", 20240701)
    assert parse_event_date("20240231", "20240301") == ("2024-03-01", 20240301)
    assert parse_event_date("", "") == (None, None)


def test_parse_mileage_rules() -> None:
    assert parse_mileage("") == MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
    assert parse_mileage(None) == MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
    assert parse_mileage("0") == MileageInfo(miles=0, mileage_valid=False, mileage_is_zero=True)
    assert parse_mileage("1") == MileageInfo(miles=1, mileage_valid=True, mileage_is_zero=False)
    assert parse_mileage("45200") == MileageInfo(miles=45200, mileage_valid=True, mileage_is_zero=False)
    assert parse_mileage("500000") == MileageInfo(miles=500000, mileage_valid=True, mileage_is_zero=False)
    assert parse_mileage("500001") == MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
    assert parse_mileage("-10") == MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
    assert parse_mileage("N/A") == MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)


def test_parse_model_year_and_bool_yn() -> None:
    assert parse_model_year("2022") == 2022
    assert parse_model_year("9999") is None
    assert parse_model_year("") is None
    assert parse_model_year("ABCD") is None

    assert parse_bool_yn("Y") is True
    assert parse_bool_yn("Yes") is True
    assert parse_bool_yn("N") is False
    assert parse_bool_yn("No") is False
    assert parse_bool_yn("") is None


# ---------------------------------------------------------------------------
# Unit tests: Strict TSV parsing (QUOTE_NONE, cp1252 fallback, width check)
# ---------------------------------------------------------------------------


def _build_complaint_row(**overrides: str) -> str:
    fields = [""] * CMPL_COL_COUNT
    idx = {name: i for i, name in enumerate(CMPL_COLUMNS)}
    defaults = {
        "CMPLID": "2052306",
        "ODINO": "11633472",
        "MFR_NAME": "Ford Motor Company",
        "MAKETXT": "FORD",
        "MODELTXT": "F-150",
        "YEARTXT": "2022",
        "CRASH": "N",
        "FAILDATE": "20250110",
        "FIRE": "N",
        "INJURED": "0",
        "DEATHS": "0",
        "COMPDESC": "SERVICE BRAKES",
        "STATE": "MI",
        "LDATE": "20250115",
        "MILES": "32100",
        "CDESCR": 'Owner reported "sudden loss of braking without closing quote',
        "PROD_TYPE": "V",
        "MEDICAL_ATTN": "Y",
        "VEHICLES_TOWED_YN": "Y",
        "STATE_OF_INCIDENT": "OH",
        "VEHICLE_OPERATOR": "WAYMO LLC",
    }
    defaults.update(overrides)
    for k, v in defaults.items():
        fields[idx[k]] = v
    return "\t".join(fields)


def test_ragged_quotes_and_cp1252_fallback(tmp_path: Path) -> None:
    tsv_path = tmp_path / "complaints_sample.txt"
    row_utf8 = _build_complaint_row(
        ODINO="11633472",
        CDESCR='Tech said "brake booster failed" and "never closed quote',
    )
    # Row 2 contains cp1252 smart quote bytes (\x93 / \x94) that are invalid UTF-8
    row_cp1252_text = _build_complaint_row(
        CMPLID="2052307",
        ODINO="11633473",
        FAILDATE="",  # triggers LDATE fallback
        LDATE="20250201",
        MILES="0",  # triggers mileage_is_zero=True, mileage_valid=False
        CDESCR="REPLACE_ME",
    )
    row_cp1252_bytes = row_cp1252_text.encode("utf-8").replace(
        b"REPLACE_ME", b"Driver heard \x93clunk\x94 sound"
    )

    tsv_path.write_bytes(row_utf8.encode("utf-8") + b"\n" + row_cp1252_bytes + b"\n")

    records, stats = parse_complaints(tsv_path)
    assert stats.total_rows_read == 2
    assert stats.rows_kept == 2
    assert stats.cp1252_fallback_lines == 1

    # Row 1: ragged quote preserved verbatim, retained fields populated
    r0 = records[0]
    assert '"never closed quote' in r0["cdescr"]
    assert r0["event_date_iso"] == "2025-01-10"
    assert r0["event_date_int"] == 20250110
    assert r0["miles"] == 32100
    assert r0["mileage_valid"] is True
    assert r0["mileage_is_zero"] is False
    assert r0["medical_attn"] is True
    assert r0["vehicles_towed"] is True
    assert r0["state_of_incident"] == "OH"
    assert r0["vehicle_operator"] == "WAYMO LLC"

    # Row 2: cp1252 decoded, event_date fell back to LDATE, miles=0 handled separately
    r1 = records[1]
    assert "clunk" in r1["cdescr"]
    assert r1["event_date_iso"] == "2025-02-01"
    assert r1["event_date_int"] == 20250201
    assert r1["miles"] == 0
    assert r1["mileage_valid"] is False
    assert r1["mileage_is_zero"] is True


def test_column_count_assertion_raises(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad_cmpl.txt"
    bad_file.write_text("col1\tcol2\tcol3\n", encoding="utf-8")

    with pytest.raises(ColumnCountError) as exc_info:
        list(iter_nhtsa_tsv(bad_file, expected_cols=CMPL_COL_COUNT, columns=CMPL_COLUMNS))
    assert exc_info.value.expected == 51
    assert exc_info.value.actual == 3
    assert exc_info.value.line_number == 1


def test_product_type_and_scope_filtering_before_dedup(tmp_path: Path) -> None:
    tsv_path = tmp_path / "complaints_filter.txt"
    rows = [
        # Valid vehicle row in scope
        _build_complaint_row(CMPLID="1", ODINO="9000001", PROD_TYPE="V", MAKETXT="TOYOTA", YEARTXT="2023"),
        # Same ODINO but Tire (PROD_TYPE='T') -> MUST be dropped before dedup
        _build_complaint_row(CMPLID="2", ODINO="9000001", PROD_TYPE="T", MAKETXT="TOYOTA", YEARTXT="2023"),
        # Equipment (PROD_TYPE='E') -> dropped
        _build_complaint_row(CMPLID="3", ODINO="9000002", PROD_TYPE="E", MAKETXT="HONDA", YEARTXT="2022"),
        # Unknown year 9999 -> dropped
        _build_complaint_row(CMPLID="4", ODINO="9000003", PROD_TYPE="V", MAKETXT="HONDA", YEARTXT="9999"),
        # Out-of-scope year 2015 -> dropped
        _build_complaint_row(CMPLID="5", ODINO="9000004", PROD_TYPE="V", MAKETXT="HONDA", YEARTXT="2015"),
        # Out-of-scope OEM JEEP -> dropped
        _build_complaint_row(CMPLID="6", ODINO="9000005", PROD_TYPE="V", MAKETXT="JEEP", YEARTXT="2022"),
    ]
    tsv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    records, stats = parse_complaints(tsv_path, apply_scope_filter=True)
    assert stats.total_rows_read == 6
    assert stats.dropped_non_vehicle == 2
    assert stats.dropped_invalid_year == 1
    assert stats.dropped_out_of_scope_year == 1
    assert stats.dropped_out_of_scope_oem == 1
    assert stats.rows_kept == 1
    assert records[0]["odino"] == "9000001"
    assert records[0]["prod_type"] == "V"

    # Parquet round-trip with strict Arrow schema
    pq_path = write_records_parquet(
        records, tmp_path / "complaints.parquet", schema=COMPLAINT_ARROW_SCHEMA
    )
    table = pq.read_table(pq_path)
    assert table.num_rows == 1
    assert table.column("odino").to_pylist() == ["9000001"]


# ---------------------------------------------------------------------------
# Sample integration tests against real downloaded files in dataset/rawdata
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip").is_file(),
    reason="Real dataset/rawdata recalls archive not present",
)
def test_sample_real_recalls_parse_and_parquet(tmp_path: Path) -> None:
    # Full scan of FLAT_RCL_POST_2010.zip (248k rows, chronologically ordered from 2010)
    records, stats = parse_recalls(
        DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip",
        apply_scope_filter=True,
    )
    assert stats.total_rows_read > 200_000
    assert stats.dropped_non_vehicle > 0
    assert stats.rows_kept > 1_000
    for rec in records[:200]:
        assert rec["rcl_type_cd"] == "V"
        assert MODEL_YEAR_MIN <= rec["model_year"] <= MODEL_YEAR_MAX
        assert rec["make_raw"].upper() in TARGET_OEMS
        assert isinstance(rec["do_not_drive"], (bool, type(None)))
        assert isinstance(rec["park_outside"], (bool, type(None)))

    pq_path = write_records_parquet(
        records[:500], tmp_path / "recalls_sample.parquet", schema=RECALL_ARROW_SCHEMA
    )
    assert pq.read_table(pq_path).num_rows == min(500, len(records))


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip").is_file(),
    reason="Real dataset/rawdata complaints archive not present",
)
def test_sample_real_complaints_parse_and_parquet(tmp_path: Path) -> None:
    records, stats = parse_complaints(
        DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip",
        apply_scope_filter=True,
        max_rows=2000,
    )
    assert stats.total_rows_read == 2000
    assert stats.rows_kept > 0
    for rec in records:
        assert rec["prod_type"] == "V"
        assert MODEL_YEAR_MIN <= rec["model_year"] <= MODEL_YEAR_MAX
        assert rec["make_raw"].upper() in TARGET_OEMS
        # Verify mileage invariants
        if rec["mileage_valid"]:
            assert 1 <= rec["miles"] <= 500_000
            assert rec["mileage_is_zero"] is False
        elif rec["mileage_is_zero"]:
            assert rec["miles"] == 0
        else:
            assert rec["miles"] is None

    pq_path = write_records_parquet(
        records, tmp_path / "complaints_sample.parquet", schema=COMPLAINT_ARROW_SCHEMA
    )
    assert pq.read_table(pq_path).num_rows == len(records)


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "tsbs" / "TSBS_RECEIVED_2025-2026.zip").is_file(),
    reason="Real dataset/rawdata TSBs archive not present",
)
def test_sample_real_tsbs_parse_and_parquet(tmp_path: Path) -> None:
    records, stats = parse_tsbs(
        DEFAULT_RAWDATA_DIR / "tsbs" / "TSBS_RECEIVED_2025-2026.zip",
        apply_scope_filter=True,
        max_rows=2000,
    )
    assert stats.total_rows_read == 2000
    assert stats.rows_kept > 0
    for rec in records:
        assert MODEL_YEAR_MIN <= rec["model_year"] <= MODEL_YEAR_MAX
        assert rec["make_raw"].upper() in TARGET_OEMS
        assert rec["nhtsa_id"] is not None

    pq_path = write_records_parquet(
        records, tmp_path / "tsbs_sample.parquet", schema=TSB_ARROW_SCHEMA
    )
    assert pq.read_table(pq_path).num_rows == len(records)


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip").is_file(),
    reason="Real dataset/rawdata investigations archive not present",
)
def test_sample_real_investigations_parse_and_parquet(tmp_path: Path) -> None:
    records, stats = parse_investigations(
        DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip",
        apply_scope_filter=True,
        max_rows=5000,
    )
    assert stats.total_rows_read == 5000
    for rec in records:
        assert MODEL_YEAR_MIN <= rec["model_year"] <= MODEL_YEAR_MAX
        assert rec["make_raw"].upper() in TARGET_OEMS
        assert rec["action_number"] is not None

    pq_path = write_records_parquet(
        records, tmp_path / "inv_sample.parquet", schema=INVESTIGATION_ARROW_SCHEMA
    )
    assert pq.read_table(pq_path).num_rows == len(records)


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_Qrtly_Rpts.zip").is_file(),
    reason="Real dataset/rawdata quarterly reports archive not present",
)
def test_sample_real_quarterly_reports_epa_and_obdex() -> None:
    q_records, q_stats = parse_recall_quarterly_reports(
        DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_Qrtly_Rpts.zip",
        max_rows=500,
    )
    assert q_stats.rows_kept == 500
    assert q_records[0]["campno"] is not None

    epa_records, epa_stats = parse_epa_vehicles(
        DEFAULT_RAWDATA_DIR / "epa" / "vehicles.csv.zip",
        apply_scope_filter=True,
        max_rows=2000,
    )
    assert epa_stats.total_rows_read == 2000
    for rec in epa_records:
        assert MODEL_YEAR_MIN <= rec["model_year"] <= MODEL_YEAR_MAX
        assert rec["make_raw"].upper() in TARGET_OEMS

    dtc_records, dtc_stats = parse_obdex_dtcs(
        DEFAULT_RAWDATA_DIR / "dtc" / "obdex_generic.min.json",
        max_rows=200,
    )
    assert dtc_stats.rows_kept == 200
    assert dtc_records[0]["code"] == "B0001"
    assert dtc_records[0]["title_en"]
