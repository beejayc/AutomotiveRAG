"""Section 3.2: Strict Parsing, Type Coercion & Product-Type Filtering.

Implements:
- Headerless NHTSA TSV parsing with ``delimiter='\\t'``, ``quoting=csv.QUOTE_NONE``
  (required for 1,341+ ragged double quotes in ``CDESCR``), UTF-8 decoding with
  ``cp1252`` fallback, and exact column-count assertion
  (``RCL=29``, ``CMPL=51``, ``TSB=14``, ``INV=11``, ``RCL_QRTLY=13``).
- Vehicle-only filtering BEFORE deduplication (``RCLTYPECD == 'V'``,
  ``PROD_TYPE == 'V'``) and PoC scope enforcement (drop ``YEARTXT == '9999'`` /
  blank, Model Year ``2018-2026``, target 8 OEMs).
- Strict ``YYYYMMDD`` date parsing into ISO dates + integer sort keys,
  complaint ``event_date`` fallback (``FAILDATE`` -> ``LDATE``), and
  complaint ``MILES`` validation (``null`` / ``0`` / valid ``1..500,000``).
- Retention of ``MEDICAL_ATTN``, ``VEHICLES_TOWED_YN``, ``STATE_OF_INCIDENT``,
  and ``VEHICLE_OPERATOR``.
- Parsers for EPA ``vehicles.csv.zip`` (84 cols), OBDex ``generic.min.json``,
  and PyArrow Parquet persistence.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

from ingestion.config import (
    MILEAGE_MAX_VALID,
    MILEAGE_MIN_VALID,
    MODEL_YEAR_MAX,
    MODEL_YEAR_MIN,
    TARGET_OEMS,
    UNKNOWN_MODEL_YEAR,
)
from ingestion.schemas import (
    CMPL_COL_COUNT,
    CMPL_COLUMNS,
    EPA_COL_COUNT,
    INV_COL_COUNT,
    INV_COLUMNS,
    RCL_COL_COUNT,
    RCL_COLUMNS,
    RCL_QRTLY_COL_COUNT,
    RCL_QRTLY_COLUMNS,
    TSB_COL_COUNT,
    TSB_COLUMNS,
)


class ColumnCountError(ValueError):
    """Raised when a parsed NHTSA TSV row does not match the exact expected width."""

    def __init__(
        self,
        source: Path | str,
        line_number: int,
        expected: int,
        actual: int,
    ) -> None:
        self.source = str(source)
        self.line_number = line_number
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"Column count mismatch in {source} at line {line_number}: "
            f"expected {expected}, got {actual}"
        )


@dataclass(frozen=True)
class MileageInfo:
    """Typed representation of NHTSA complaint ``MILES`` per Section 3.2."""

    miles: int | None
    mileage_valid: bool
    mileage_is_zero: bool


@dataclass
class ParseStats:
    """Row-level accounting produced by each Section 3.2 parser."""

    source: str
    total_rows_read: int = 0
    rows_kept: int = 0
    dropped_non_vehicle: int = 0
    dropped_invalid_year: int = 0
    dropped_out_of_scope_year: int = 0
    dropped_out_of_scope_oem: int = 0
    cp1252_fallback_lines: int = 0


# ---------------------------------------------------------------------------
# Type coercion helpers
# ---------------------------------------------------------------------------


def clean_str(raw: str | None) -> str | None:
    """Strip surrounding whitespace; coerce empty strings to ``None``."""
    if raw is None:
        return None
    val = raw.strip()
    return val if val else None


def parse_yyyymmdd(raw: str | None) -> tuple[str | None, int | None]:
    """Parse a ``YYYYMMDD`` string into ``(iso_date, int_sort_key)``.

    Returns ``(None, None)`` for blank, non-8-digit, or invalid calendar dates
    (e.g. ``00000000``, ``99999999``, ``20230230``).
    """
    val = clean_str(raw)
    if val is None or len(val) != 8 or not val.isdigit():
        return None, None
    year = int(val[0:4])
    month = int(val[4:6])
    day = int(val[6:8])
    if year < 1900 or year > 2100:
        return None, None
    try:
        parsed = dt.date(year, month, day)
    except ValueError:
        return None, None
    return parsed.isoformat(), int(val)


def parse_event_date(
    faildate: str | None, ldate: str | None
) -> tuple[str | None, int | None]:
    """Resolve complaint ``event_date``: ``FAILDATE`` with fallback to ``LDATE``."""
    iso, key = parse_yyyymmdd(faildate)
    if iso is not None:
        return iso, key
    return parse_yyyymmdd(ldate)


def parse_model_year(raw: str | None) -> int | None:
    """Parse a 4-digit model year, dropping ``9999``, blank, or invalid values."""
    val = clean_str(raw)
    if val is None or not val.isdigit():
        return None
    year = int(val)
    if year == UNKNOWN_MODEL_YEAR or year < 1900 or year > 2100:
        return None
    return year


def parse_mileage(raw: str | None) -> MileageInfo:
    """Parse complaint ``MILES`` per Section 3.2 rules.

    - Empty, non-numeric, negative, or ``> 500,000`` -> ``miles=None``,
      ``mileage_valid=False``, ``mileage_is_zero=False``.
    - ``0`` -> handled separately: ``miles=0``, ``mileage_valid=False``,
      ``mileage_is_zero=True``.
    - ``1..500,000`` -> ``miles=val``, ``mileage_valid=True``,
      ``mileage_is_zero=False``.
    """
    val = clean_str(raw)
    if val is None:
        return MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
    try:
        num = int(val)
    except ValueError:
        try:
            fnum = float(val)
            if not fnum.is_integer():
                return MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
            num = int(fnum)
        except ValueError:
            return MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)

    if num < 0 or num > MILEAGE_MAX_VALID:
        return MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)
    if num == 0:
        return MileageInfo(miles=0, mileage_valid=False, mileage_is_zero=True)
    if MILEAGE_MIN_VALID <= num <= MILEAGE_MAX_VALID:
        return MileageInfo(miles=num, mileage_valid=True, mileage_is_zero=False)
    return MileageInfo(miles=None, mileage_valid=False, mileage_is_zero=False)


def parse_bool_yn(raw: str | None) -> bool | None:
    """Parse ``Y``/``N`` or ``Yes``/``No`` flags into booleans (blank -> ``None``)."""
    val = clean_str(raw)
    if val is None:
        return None
    upper = val.upper()
    if upper in {"Y", "YES", "1", "TRUE"}:
        return True
    if upper in {"N", "NO", "0", "FALSE"}:
        return False
    return None


def parse_int(raw: str | None) -> int | None:
    """Safely parse an integer string; return ``None`` if blank or non-numeric."""
    val = clean_str(raw)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def _is_target_oem(make_raw: str | None, target_oems: frozenset[str]) -> bool:
    if not make_raw:
        return False
    return make_raw.strip().upper() in target_oems


# ---------------------------------------------------------------------------
# Low-level strict NHTSA TSV reader (QUOTE_NONE + UTF-8/cp1252 + width check)
# ---------------------------------------------------------------------------


def _decode_line(raw_bytes: bytes) -> tuple[str, bool]:
    """Decode a line as UTF-8, falling back to cp1252 if needed."""
    try:
        return raw_bytes.decode("utf-8"), False
    except UnicodeDecodeError:
        return raw_bytes.decode("cp1252", errors="replace"), True


def _iter_binary_lines(
    source_path: Path, inner_filename: str | None = None
) -> Iterator[bytes]:
    """Yield raw line bytes from either a plain file or a ``.zip`` archive."""
    source_path = Path(source_path)
    if source_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(source_path, "r") as zf:
            if inner_filename is None:
                txt_members = [
                    n for n in zf.namelist() if not n.endswith("/") and n.lower().endswith((".txt", ".tsv"))
                ]
                if len(txt_members) != 1:
                    raise ValueError(
                        f"Expected 1 .txt/.tsv member in {source_path}, found {txt_members}"
                    )
                inner_filename = txt_members[0]
            with zf.open(inner_filename, "r") as member:
                for raw_line in member:
                    yield raw_line
    else:
        with source_path.open("rb") as fh:
            for raw_line in fh:
                yield raw_line


def iter_nhtsa_tsv(
    source_path: Path | str,
    *,
    expected_cols: int,
    columns: Sequence[str],
    inner_filename: str | None = None,
    stats: ParseStats | None = None,
    max_rows: int | None = None,
) -> Iterator[dict[str, str]]:
    """Stream headerless NHTSA TSV rows with ``QUOTE_NONE`` and exact width check.

    - Uses ``csv.reader(..., delimiter='\\t', quoting=csv.QUOTE_NONE)`` so ragged
      double quotes in narrative fields (like ``CDESCR``) never corrupt parsing.
    - Decodes each line as UTF-8 with ``cp1252`` fallback.
    - Asserts ``len(row) == expected_cols`` on every non-empty line, raising
      :class:`ColumnCountError` on mismatch.
    """
    if len(columns) != expected_cols:
        raise ValueError(
            f"columns length ({len(columns)}) != expected_cols ({expected_cols})"
        )

    path = Path(source_path)
    yielded = 0

    for line_no, raw_bytes in enumerate(_iter_binary_lines(path, inner_filename), start=1):
        if not raw_bytes or raw_bytes in {b"\n", b"\r\n"}:
            continue

        line_text, used_cp1252 = _decode_line(raw_bytes)
        if used_cp1252 and stats is not None:
            stats.cp1252_fallback_lines += 1

        # Strip trailing line terminators while preserving trailing empty tab fields.
        line_text = line_text.rstrip("\r\n")
        if not line_text:
            continue

        row = next(csv.reader([line_text], delimiter="\t", quoting=csv.QUOTE_NONE))
        if len(row) != expected_cols:
            raise ColumnCountError(path, line_no, expected_cols, len(row))

        yield dict(zip(columns, row))
        yielded += 1
        if max_rows is not None and yielded >= max_rows:
            break


# ---------------------------------------------------------------------------
# Dataset-specific Section 3.2 parsers (with product-type & PoC scope filters)
# ---------------------------------------------------------------------------


def parse_recalls(
    source_path: Path | str,
    *,
    apply_scope_filter: bool = True,
    target_oems: frozenset[str] = TARGET_OEMS,
    year_min: int = MODEL_YEAR_MIN,
    year_max: int = MODEL_YEAR_MAX,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse ``FLAT_RCL_POST_2010`` (29 cols), filtering ``RCLTYPECD == 'V'`` first."""
    stats = ParseStats(source=str(source_path))
    records: list[dict[str, Any]] = []

    for raw in iter_nhtsa_tsv(
        source_path,
        expected_cols=RCL_COL_COUNT,
        columns=RCL_COLUMNS,
        stats=stats,
        max_rows=max_rows,
    ):
        stats.total_rows_read += 1

        rcl_type = (clean_str(raw["RCLTYPECD"]) or "").upper()
        if rcl_type != "V":
            stats.dropped_non_vehicle += 1
            continue

        model_year = parse_model_year(raw["YEARTXT"])
        if model_year is None:
            stats.dropped_invalid_year += 1
            continue

        if apply_scope_filter:
            if not (year_min <= model_year <= year_max):
                stats.dropped_out_of_scope_year += 1
                continue
            if not _is_target_oem(raw["MAKETXT"], target_oems):
                stats.dropped_out_of_scope_oem += 1
                continue

        bgman_iso, bgman_int = parse_yyyymmdd(raw["BGMAN"])
        endman_iso, endman_int = parse_yyyymmdd(raw["ENDMAN"])
        odate_iso, odate_int = parse_yyyymmdd(raw["ODATE"])
        rcdate_iso, rcdate_int = parse_yyyymmdd(raw["RCDATE"])
        datea_iso, datea_int = parse_yyyymmdd(raw["DATEA"])

        records.append(
            {
                "record_id": parse_int(raw["RECORD_ID"]),
                "campno": clean_str(raw["CAMPNO"]),
                "make_raw": clean_str(raw["MAKETXT"]),
                "model_raw": clean_str(raw["MODELTXT"]),
                "model_year": model_year,
                "mfg_camp_no": clean_str(raw["MFGCAMPNO"]),
                "comp_name": clean_str(raw["COMPNAME"]),
                "mfg_name": clean_str(raw["MFGNAME"]),
                "bgman_iso": bgman_iso,
                "bgman_int": bgman_int,
                "endman_iso": endman_iso,
                "endman_int": endman_int,
                "rcl_type_cd": rcl_type,
                "pot_aff": parse_int(raw["POTAFF"]),
                "odate_iso": odate_iso,
                "odate_int": odate_int,
                "influenced_by": clean_str(raw["INFLUENCED_BY"]),
                "mfg_txt": clean_str(raw["MFGTXT"]),
                "rcdate_iso": rcdate_iso,
                "rcdate_int": rcdate_int,
                "datea_iso": datea_iso,
                "datea_int": datea_int,
                "rpno": clean_str(raw["RPNO"]),
                "fmvss": clean_str(raw["FMVSS"]),
                "desc_defect": clean_str(raw["DESC_DEFECT"]),
                "consequence_defect": clean_str(raw["CONEQUENCE_DEFECT"]),
                "corrective_action": clean_str(raw["CORRECTIVE_ACTION"]),
                "notes": clean_str(raw["NOTES"]),
                "rcl_cmpt_id": clean_str(raw["RCL_CMPT_ID"]),
                "mfr_comp_name": clean_str(raw["MFR_COMP_NAME"]),
                "mfr_comp_desc": clean_str(raw["MFR_COMP_DESC"]),
                "mfr_comp_ptno": clean_str(raw["MFR_COMP_PTNO"]),
                "do_not_drive": parse_bool_yn(raw["DO_NOT_DRIVE"]),
                "park_outside": parse_bool_yn(raw["PARK_OUTSIDE"]),
            }
        )
        stats.rows_kept += 1

    return records, stats


def parse_complaints(
    source_path: Path | str,
    *,
    apply_scope_filter: bool = True,
    target_oems: frozenset[str] = TARGET_OEMS,
    year_min: int = MODEL_YEAR_MIN,
    year_max: int = MODEL_YEAR_MAX,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse ``COMPLAINTS_RECEIVED_*`` (51 cols), filtering ``PROD_TYPE == 'V'`` first."""
    stats = ParseStats(source=str(source_path))
    records: list[dict[str, Any]] = []

    for raw in iter_nhtsa_tsv(
        source_path,
        expected_cols=CMPL_COL_COUNT,
        columns=CMPL_COLUMNS,
        stats=stats,
        max_rows=max_rows,
    ):
        stats.total_rows_read += 1

        prod_type = (clean_str(raw["PROD_TYPE"]) or "").upper()
        if prod_type != "V":
            stats.dropped_non_vehicle += 1
            continue

        model_year = parse_model_year(raw["YEARTXT"])
        if model_year is None:
            stats.dropped_invalid_year += 1
            continue

        if apply_scope_filter:
            if not (year_min <= model_year <= year_max):
                stats.dropped_out_of_scope_year += 1
                continue
            if not _is_target_oem(raw["MAKETXT"], target_oems):
                stats.dropped_out_of_scope_oem += 1
                continue

        faildate_iso, faildate_int = parse_yyyymmdd(raw["FAILDATE"])
        ldate_iso, ldate_int = parse_yyyymmdd(raw["LDATE"])
        datea_iso, datea_int = parse_yyyymmdd(raw["DATEA"])
        event_date_iso, event_date_int = parse_event_date(raw["FAILDATE"], raw["LDATE"])
        mileage = parse_mileage(raw["MILES"])

        records.append(
            {
                "cmpl_id": clean_str(raw["CMPLID"]),
                "odino": clean_str(raw["ODINO"]),
                "mfr_name": clean_str(raw["MFR_NAME"]),
                "make_raw": clean_str(raw["MAKETXT"]),
                "model_raw": clean_str(raw["MODELTXT"]),
                "model_year": model_year,
                "prod_type": prod_type,
                "crash": parse_bool_yn(raw["CRASH"]),
                "fire": parse_bool_yn(raw["FIRE"]),
                "injured": parse_int(raw["INJURED"]),
                "deaths": parse_int(raw["DEATHS"]),
                "comp_desc": clean_str(raw["COMPDESC"]),
                "state": clean_str(raw["STATE"]),
                "state_of_incident": clean_str(raw["STATE_OF_INCIDENT"]),
                "vehicle_operator": clean_str(raw["VEHICLE_OPERATOR"]),
                "vin_prefix": clean_str(raw["VIN"]),
                "faildate_iso": faildate_iso,
                "faildate_int": faildate_int,
                "ldate_iso": ldate_iso,
                "ldate_int": ldate_int,
                "datea_iso": datea_iso,
                "datea_int": datea_int,
                "event_date_iso": event_date_iso,
                "event_date_int": event_date_int,
                "miles": mileage.miles,
                "mileage_valid": mileage.mileage_valid,
                "mileage_is_zero": mileage.mileage_is_zero,
                "occurrences": parse_int(raw["OCCURENCES"]),
                "veh_speed": parse_int(raw["VEH_SPEED"]),
                "cdescr": clean_str(raw["CDESCR"]),
                "cmpl_type": clean_str(raw["CMPL_TYPE"]),
                "police_rpt": parse_bool_yn(raw["POLICE_RPT_YN"]),
                "medical_attn": parse_bool_yn(raw["MEDICAL_ATTN"]),
                "vehicles_towed": parse_bool_yn(raw["VEHICLES_TOWED_YN"]),
                "orig_owner": parse_bool_yn(raw["ORIG_OWNER_YN"]),
                "drive_train": clean_str(raw["DRIVE_TRAIN"]),
                "fuel_type": clean_str(raw["FUEL_TYPE"]),
                "trans_type": clean_str(raw["TRANS_TYPE"]),
            }
        )
        stats.rows_kept += 1

    return records, stats


def parse_tsbs(
    source_path: Path | str,
    *,
    apply_scope_filter: bool = True,
    target_oems: frozenset[str] = TARGET_OEMS,
    year_min: int = MODEL_YEAR_MIN,
    year_max: int = MODEL_YEAR_MAX,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse ``TSBS_RECEIVED_*`` (14 cols), dropping ``YEARTXT == '9999'`` / blank."""
    stats = ParseStats(source=str(source_path))
    records: list[dict[str, Any]] = []

    for raw in iter_nhtsa_tsv(
        source_path,
        expected_cols=TSB_COL_COUNT,
        columns=TSB_COLUMNS,
        stats=stats,
        max_rows=max_rows,
    ):
        stats.total_rows_read += 1

        model_year = parse_model_year(raw["YEARTXT"])
        if model_year is None:
            stats.dropped_invalid_year += 1
            continue

        if apply_scope_filter:
            if not (year_min <= model_year <= year_max):
                stats.dropped_out_of_scope_year += 1
                continue
            if not _is_target_oem(raw["MAKETXT"], target_oems):
                stats.dropped_out_of_scope_oem += 1
                continue

        date_added_iso, date_added_int = parse_yyyymmdd(raw["DATE_ADDED"])
        mfr_comm_iso, mfr_comm_int = parse_yyyymmdd(raw["MFR_COMM_DATE"])

        records.append(
            {
                "nhtsa_id": clean_str(raw["NHTSA_ID"]),
                "repl_bulletin_no": clean_str(raw["REPL_BULLETIN_NO"]),
                "date_added_iso": date_added_iso,
                "date_added_int": date_added_int,
                "tsb_doc_id": clean_str(raw["TSB_DOC_ID"]),
                "mfr_comm_date_iso": mfr_comm_iso,
                "mfr_comm_date_int": mfr_comm_int,
                "mfr_campaign_sw_id": clean_str(raw["MFR_CAMPAIGN_SW_ID"]),
                "comm_type": clean_str(raw["COMM_TYPE"]),
                "make_raw": clean_str(raw["MAKETXT"]),
                "model_raw": clean_str(raw["MODELTXT"]),
                "model_year": model_year,
                "comp_name": clean_str(raw["COMPNAME"]),
                "mfr_comp_sys": clean_str(raw["MFR_COMP_SYS"]),
                "mfr_comp_subsys": clean_str(raw["MFR_COMP_SUBSYS"]),
                "summary": clean_str(raw["SUMMARY"]),
            }
        )
        stats.rows_kept += 1

    return records, stats


def parse_investigations(
    source_path: Path | str,
    *,
    apply_scope_filter: bool = True,
    target_oems: frozenset[str] = TARGET_OEMS,
    year_min: int = MODEL_YEAR_MIN,
    year_max: int = MODEL_YEAR_MAX,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse ``FLAT_INV`` (11 cols), dropping ``YEAR == '9999'`` / blank."""
    stats = ParseStats(source=str(source_path))
    records: list[dict[str, Any]] = []

    for raw in iter_nhtsa_tsv(
        source_path,
        expected_cols=INV_COL_COUNT,
        columns=INV_COLUMNS,
        stats=stats,
        max_rows=max_rows,
    ):
        stats.total_rows_read += 1

        model_year = parse_model_year(raw["YEAR"])
        if model_year is None:
            stats.dropped_invalid_year += 1
            continue

        if apply_scope_filter:
            if not (year_min <= model_year <= year_max):
                stats.dropped_out_of_scope_year += 1
                continue
            if not _is_target_oem(raw["MAKE"], target_oems):
                stats.dropped_out_of_scope_oem += 1
                continue

        odate_iso, odate_int = parse_yyyymmdd(raw["ODATE"])
        cdate_iso, cdate_int = parse_yyyymmdd(raw["CDATE"])

        records.append(
            {
                "action_number": clean_str(raw["ACTION_NUMBER"]),
                "make_raw": clean_str(raw["MAKE"]),
                "model_raw": clean_str(raw["MODEL"]),
                "model_year": model_year,
                "comp_name": clean_str(raw["COMPNAME"]),
                "mfr_name": clean_str(raw["MFR_NAME"]),
                "odate_iso": odate_iso,
                "odate_int": odate_int,
                "cdate_iso": cdate_iso,
                "cdate_int": cdate_int,
                "campno": clean_str(raw["CAMPNO"]),
                "subject": clean_str(raw["SUBJECT"]),
                "summary": clean_str(raw["SUMMARY"]),
            }
        )
        stats.rows_kept += 1

    return records, stats


def parse_recall_quarterly_reports(
    source_path: Path | str,
    *,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse optional ``FLAT_RCL_Qrtly_Rpts`` enrichment file (13 cols)."""
    stats = ParseStats(source=str(source_path))
    records: list[dict[str, Any]] = []

    for raw in iter_nhtsa_tsv(
        source_path,
        expected_cols=RCL_QRTLY_COL_COUNT,
        columns=RCL_QRTLY_COLUMNS,
        stats=stats,
        max_rows=max_rows,
    ):
        stats.total_rows_read += 1
        odate_iso, odate_int = parse_yyyymmdd(raw["ODATE"])
        subm_iso, subm_int = parse_yyyymmdd(raw["SUBMDATE"])
        records.append(
            {
                "mfg_txt": clean_str(raw["MFGTXT"]),
                "campno": clean_str(raw["CAMPNO"]),
                "mfg_camp_no": clean_str(raw["MFGCAMPNO"]),
                "rcl_subj": clean_str(raw["RCLSUBJ"]),
                "odate_iso": odate_iso,
                "odate_int": odate_int,
                "rpt_no": parse_int(raw["RPTNO"]),
                "rpt_qtr": clean_str(raw["RPTQTR"]),
                "involved": parse_int(raw["INVOLVED"]),
                "ttl_remedied": parse_int(raw["TTLREMEDIED"]),
                "ttl_unreach": parse_int(raw["TTLUNREACH"]),
                "ttl_removed": parse_int(raw["TTLREMOVED"]),
                "subm_date_iso": subm_iso,
                "subm_date_int": subm_int,
            }
        )
        stats.rows_kept += 1

    return records, stats


def parse_epa_vehicles(
    source_path: Path | str,
    *,
    apply_scope_filter: bool = True,
    target_oems: frozenset[str] = TARGET_OEMS,
    year_min: int = MODEL_YEAR_MIN,
    year_max: int = MODEL_YEAR_MAX,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse EPA ``vehicles.csv.zip`` (84-column headered CSV)."""
    path = Path(source_path)
    stats = ParseStats(source=str(path))
    records: list[dict[str, Any]] = []

    def _open_csv() -> io.TextIOWrapper:
        if path.suffix.lower() == ".zip":
            zf = zipfile.ZipFile(path, "r")
            csv_members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if len(csv_members) != 1:
                zf.close()
                raise ValueError(f"Expected 1 .csv member in {path}, found {csv_members}")
            raw_stream: BinaryIO = zf.open(csv_members[0], "r")  # type: ignore[assignment]
            wrapper = io.TextIOWrapper(raw_stream, encoding="utf-8", newline="")
            wrapper._zipfile = zf  # type: ignore[attr-defined]
            return wrapper
        return path.open("r", encoding="utf-8", newline="")

    fh = _open_csv()
    try:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            return records, stats
        if len(header) != EPA_COL_COUNT:
            raise ColumnCountError(path, 1, EPA_COL_COUNT, len(header))

        for line_no, row in enumerate(reader, start=2):
            if max_rows is not None and stats.total_rows_read >= max_rows:
                break
            if len(row) != EPA_COL_COUNT:
                raise ColumnCountError(path, line_no, EPA_COL_COUNT, len(row))
            stats.total_rows_read += 1

            row_dict = dict(zip(header, row))
            model_year = parse_model_year(row_dict.get("year"))
            if model_year is None:
                stats.dropped_invalid_year += 1
                continue

            if apply_scope_filter:
                if not (year_min <= model_year <= year_max):
                    stats.dropped_out_of_scope_year += 1
                    continue
                if not _is_target_oem(row_dict.get("make"), target_oems):
                    stats.dropped_out_of_scope_oem += 1
                    continue

            cyl_raw = clean_str(row_dict.get("cylinders"))
            displ_raw = clean_str(row_dict.get("displ"))
            comb08_raw = clean_str(row_dict.get("comb08"))
            records.append(
                {
                    "make_raw": clean_str(row_dict.get("make")),
                    "model_raw": clean_str(row_dict.get("model")),
                    "base_model": clean_str(row_dict.get("baseModel")),
                    "model_year": model_year,
                    "vclass": clean_str(row_dict.get("VClass")),
                    "drive": clean_str(row_dict.get("drive")),
                    "fuel_type1": clean_str(row_dict.get("fuelType1")),
                    "atv_type": clean_str(row_dict.get("atvType")),
                    "cylinders": int(float(cyl_raw)) if cyl_raw else None,
                    "displ": float(displ_raw) if displ_raw else None,
                    "ev_motor": clean_str(row_dict.get("evMotor")),
                    "comb08": int(comb08_raw) if comb08_raw and comb08_raw.isdigit() else None,
                }
            )
            stats.rows_kept += 1
    finally:
        zf_ref = getattr(fh, "_zipfile", None)
        fh.close()
        if zf_ref is not None:
            zf_ref.close()

    return records, stats


def parse_obdex_dtcs(
    source_path: Path | str,
    *,
    max_rows: int | None = None,
) -> tuple[list[dict[str, Any]], ParseStats]:
    """Parse ``obdex_generic.min.json`` extracting English (``.en``) fields."""
    path = Path(source_path)
    stats = ParseStats(source=str(path))
    raw_items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        raise ValueError(f"Expected JSON array in {path}, got {type(raw_items).__name__}")

    records: list[dict[str, Any]] = []
    for item in raw_items:
        stats.total_rows_read += 1
        title = item.get("title")
        desc = item.get("description")
        records.append(
            {
                "code": clean_str(item.get("code")),
                "category": clean_str(item.get("category")),
                "title_en": clean_str(title.get("en")) if isinstance(title, dict) else clean_str(title),
                "description_en": clean_str(desc.get("en")) if isinstance(desc, dict) else clean_str(desc),
                "affected_components": item.get("affected_components") or [],
                "common_causes": item.get("common_causes") or [],
                "symptoms": item.get("symptoms") or [],
                "related_codes": item.get("related_codes") or [],
            }
        )
        stats.rows_kept += 1
        if max_rows is not None and stats.total_rows_read >= max_rows:
            break

    return records, stats


# ---------------------------------------------------------------------------
# Parquet persistence
# ---------------------------------------------------------------------------


def write_records_parquet(
    records: list[dict[str, Any]],
    output_path: Path | str,
    *,
    schema: pa.Schema | None = None,
) -> Path:
    """Persist parsed Section 3.2 records to a ZSTD-compressed Parquet file."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if schema is not None:
        table = pa.Table.from_pylist(records, schema=schema)
    else:
        table = pa.Table.from_pylist(records)
    pq.write_table(table, out, compression="zstd")
    return out
