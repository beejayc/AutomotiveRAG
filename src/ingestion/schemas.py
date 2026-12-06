"""Section 3.2: Exact verified NHTSA flat-file schemas and PyArrow table schemas."""

from __future__ import annotations

import pyarrow as pa

# NHTSA Recalls (FLAT_RCL_POST_2010.txt) — 29 columns per RCL.txt (May 2025)
# Note: Col 21 is intentionally spelled CONEQUENCE_DEFECT (missing 'S') in NHTSA spec.
RCL_COLUMNS: tuple[str, ...] = (
    "RECORD_ID",
    "CAMPNO",
    "MAKETXT",
    "MODELTXT",
    "YEARTXT",
    "MFGCAMPNO",
    "COMPNAME",
    "MFGNAME",
    "BGMAN",
    "ENDMAN",
    "RCLTYPECD",
    "POTAFF",
    "ODATE",
    "INFLUENCED_BY",
    "MFGTXT",
    "RCDATE",
    "DATEA",
    "RPNO",
    "FMVSS",
    "DESC_DEFECT",
    "CONEQUENCE_DEFECT",
    "CORRECTIVE_ACTION",
    "NOTES",
    "RCL_CMPT_ID",
    "MFR_COMP_NAME",
    "MFR_COMP_DESC",
    "MFR_COMP_PTNO",
    "DO_NOT_DRIVE",
    "PARK_OUTSIDE",
)
RCL_COL_COUNT: int = 29
assert len(RCL_COLUMNS) == RCL_COL_COUNT

# NHTSA Recall Quarterly Reports (FLAT_RCL_Qrtly_Rpts.txt) — 13 columns per RCL_Qtrly_Rpts.txt
RCL_QRTLY_COLUMNS: tuple[str, ...] = (
    "MFGTXT",
    "CAMPNO",
    "MFGCAMPNO",
    "RCLSUBJ",
    "ODATE",
    "ODATEEND",
    "RPTNO",
    "RPTQTR",
    "INVOLVED",
    "TTLREMEDIED",
    "TTLUNREACH",
    "TTLREMOVED",
    "SUBMDATE",
)
RCL_QRTLY_COL_COUNT: int = 13
assert len(RCL_QRTLY_COLUMNS) == RCL_QRTLY_COL_COUNT

# NHTSA Complaints (COMPLAINTS_RECEIVED_*.txt) — 51 columns per CMPL.txt (Apr 2026)
CMPL_COLUMNS: tuple[str, ...] = (
    "CMPLID",
    "ODINO",
    "MFR_NAME",
    "MAKETXT",
    "MODELTXT",
    "YEARTXT",
    "CRASH",
    "FAILDATE",
    "FIRE",
    "INJURED",
    "DEATHS",
    "COMPDESC",
    "CITY",
    "STATE",
    "VIN",
    "DATEA",
    "LDATE",
    "MILES",
    "OCCURENCES",
    "CDESCR",
    "CMPL_TYPE",
    "POLICE_RPT_YN",
    "PURCH_DT",
    "ORIG_OWNER_YN",
    "ANTI_BRAKES_YN",
    "CRUISE_CONT_YN",
    "NUM_CYLS",
    "DRIVE_TRAIN",
    "FUEL_SYS",
    "FUEL_TYPE",
    "TRANS_TYPE",
    "VEH_SPEED",
    "DOT",
    "TIRE_SIZE",
    "LOC_OF_TIRE",
    "TIRE_FAIL_TYPE",
    "ORIG_EQUIP_YN",
    "MANUF_DT",
    "SEAT_TYPE",
    "RESTRAINT_TYPE",
    "DEALER_NAME",
    "DEALER_TEL",
    "DEALER_CITY",
    "DEALER_STATE",
    "DEALER_ZIP",
    "PROD_TYPE",
    "REPAIRED_YN",
    "MEDICAL_ATTN",
    "VEHICLES_TOWED_YN",
    "STATE_OF_INCIDENT",
    "VEHICLE_OPERATOR",
)
CMPL_COL_COUNT: int = 51
assert len(CMPL_COLUMNS) == CMPL_COL_COUNT

# NHTSA TSBs / Manufacturer Communications (TSBS_RECEIVED_*.txt) — 14 columns per TSBS.txt (Sep 2026)
TSB_COLUMNS: tuple[str, ...] = (
    "NHTSA_ID",
    "REPL_BULLETIN_NO",
    "DATE_ADDED",
    "TSB_DOC_ID",
    "MFR_COMM_DATE",
    "MFR_CAMPAIGN_SW_ID",
    "COMM_TYPE",
    "MAKETXT",
    "MODELTXT",
    "YEARTXT",
    "COMPNAME",
    "MFR_COMP_SYS",
    "MFR_COMP_SUBSYS",
    "SUMMARY",
)
TSB_COL_COUNT: int = 14
assert len(TSB_COLUMNS) == TSB_COL_COUNT

# NHTSA Investigations (FLAT_INV.txt) — 11 columns per INV.txt
INV_COLUMNS: tuple[str, ...] = (
    "ACTION_NUMBER",
    "MAKE",
    "MODEL",
    "YEAR",
    "COMPNAME",
    "MFR_NAME",
    "ODATE",
    "CDATE",
    "CAMPNO",
    "SUBJECT",
    "SUMMARY",
)
INV_COL_COUNT: int = 11
assert len(INV_COLUMNS) == INV_COL_COUNT

# Non-TSV verified column counts
EPA_COL_COUNT: int = 84
DOT_RECALLS_COL_COUNT: int = 15

# PyArrow schemas for Section 3.2 parsed & filtered Silver-stage tables
RECALL_ARROW_SCHEMA = pa.schema(
    [
        ("record_id", pa.int64()),
        ("campno", pa.string()),
        ("make_raw", pa.string()),
        ("model_raw", pa.string()),
        ("model_year", pa.int32()),
        ("mfg_camp_no", pa.string()),
        ("comp_name", pa.string()),
        ("mfg_name", pa.string()),
        ("bgman_iso", pa.string()),
        ("bgman_int", pa.int32()),
        ("endman_iso", pa.string()),
        ("endman_int", pa.int32()),
        ("rcl_type_cd", pa.string()),
        ("pot_aff", pa.int64()),
        ("odate_iso", pa.string()),
        ("odate_int", pa.int32()),
        ("influenced_by", pa.string()),
        ("mfg_txt", pa.string()),
        ("rcdate_iso", pa.string()),
        ("rcdate_int", pa.int32()),
        ("datea_iso", pa.string()),
        ("datea_int", pa.int32()),
        ("rpno", pa.string()),
        ("fmvss", pa.string()),
        ("desc_defect", pa.string()),
        ("consequence_defect", pa.string()),
        ("corrective_action", pa.string()),
        ("notes", pa.string()),
        ("rcl_cmpt_id", pa.string()),
        ("mfr_comp_name", pa.string()),
        ("mfr_comp_desc", pa.string()),
        ("mfr_comp_ptno", pa.string()),
        ("do_not_drive", pa.bool_()),
        ("park_outside", pa.bool_()),
    ]
)

COMPLAINT_ARROW_SCHEMA = pa.schema(
    [
        ("cmpl_id", pa.string()),
        ("odino", pa.string()),
        ("mfr_name", pa.string()),
        ("make_raw", pa.string()),
        ("model_raw", pa.string()),
        ("model_year", pa.int32()),
        ("prod_type", pa.string()),
        ("crash", pa.bool_()),
        ("fire", pa.bool_()),
        ("injured", pa.int32()),
        ("deaths", pa.int32()),
        ("comp_desc", pa.string()),
        ("state", pa.string()),
        ("state_of_incident", pa.string()),
        ("vehicle_operator", pa.string()),
        ("vin_prefix", pa.string()),
        ("faildate_iso", pa.string()),
        ("faildate_int", pa.int32()),
        ("ldate_iso", pa.string()),
        ("ldate_int", pa.int32()),
        ("datea_iso", pa.string()),
        ("datea_int", pa.int32()),
        ("event_date_iso", pa.string()),
        ("event_date_int", pa.int32()),
        ("miles", pa.int32()),
        ("mileage_valid", pa.bool_()),
        ("mileage_is_zero", pa.bool_()),
        ("occurrences", pa.int32()),
        ("veh_speed", pa.int32()),
        ("cdescr", pa.string()),
        ("cmpl_type", pa.string()),
        ("police_rpt", pa.bool_()),
        ("medical_attn", pa.bool_()),
        ("vehicles_towed", pa.bool_()),
        ("orig_owner", pa.bool_()),
        ("drive_train", pa.string()),
        ("fuel_type", pa.string()),
        ("trans_type", pa.string()),
    ]
)

TSB_ARROW_SCHEMA = pa.schema(
    [
        ("nhtsa_id", pa.string()),
        ("repl_bulletin_no", pa.string()),
        ("date_added_iso", pa.string()),
        ("date_added_int", pa.int32()),
        ("tsb_doc_id", pa.string()),
        ("mfr_comm_date_iso", pa.string()),
        ("mfr_comm_date_int", pa.int32()),
        ("mfr_campaign_sw_id", pa.string()),
        ("comm_type", pa.string()),
        ("make_raw", pa.string()),
        ("model_raw", pa.string()),
        ("model_year", pa.int32()),
        ("comp_name", pa.string()),
        ("mfr_comp_sys", pa.string()),
        ("mfr_comp_subsys", pa.string()),
        ("summary", pa.string()),
    ]
)

INVESTIGATION_ARROW_SCHEMA = pa.schema(
    [
        ("action_number", pa.string()),
        ("make_raw", pa.string()),
        ("model_raw", pa.string()),
        ("model_year", pa.int32()),
        ("comp_name", pa.string()),
        ("mfr_name", pa.string()),
        ("odate_iso", pa.string()),
        ("odate_int", pa.int32()),
        ("cdate_iso", pa.string()),
        ("cdate_int", pa.int32()),
        ("campno", pa.string()),
        ("subject", pa.string()),
        ("summary", pa.string()),
    ]
)
