"""Tests for Section 3.3: Canonical Entity Resolution (Unit + Real Rawdata Verification)."""

from __future__ import annotations

import pytest

from ingestion.canonicalizer import (
    VALID_INV_TYPES,
    canonicalize_campaign_id,
    canonicalize_component,
    canonicalize_make,
    canonicalize_model,
    canonicalize_vehicle,
    canonicalize_vpic_record,
    derive_dtc_taxonomy,
    derive_investigation_fields,
)
from ingestion.config import DEFAULT_RAWDATA_DIR
from ingestion.parsers import (
    parse_epa_vehicles,
    parse_investigations,
    parse_obdex_dtcs,
    parse_recalls,
)


# ---------------------------------------------------------------------------
# Unit tests: Make / OEM
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("FORD MOTOR COMPANY", "FORD"),
        ("ford motor co.", "FORD"),
        ("KIA MOTOR", "KIA"),
        ("Kia America, Inc.", "KIA"),
        ("Honda (American Honda Motor Co.)", "HONDA"),
        ("TOYOTA MOTOR NORTH AMERICA", "TOYOTA"),
        ("Chevrolet", "CHEVROLET"),
        ("Tesla, Inc.", "TESLA"),
        ("HYUNDAI MOTOR AMERICA", "HYUNDAI"),
        ("SUBARU OF AMERICA, INC.", "SUBARU"),
        ("", None),
        (None, None),
    ],
)
def test_canonicalize_make(raw: str | None, expected: str | None) -> None:
    assert canonicalize_make(raw) == expected


# ---------------------------------------------------------------------------
# Unit tests: Model, EPA EV Guard, vPIC Merge & Vehicle Key
# ---------------------------------------------------------------------------


def test_canonicalize_model_punctuation_and_spacing() -> None:
    assert canonicalize_model("F150") == "F-150"
    assert canonicalize_model("F 150") == "F-150"
    assert canonicalize_model("f-150") == "F-150"
    assert canonicalize_model("CRV") == "CR-V"
    assert canonicalize_model("CR V") == "CR-V"
    assert canonicalize_model("RAV 4") == "RAV4"
    assert canonicalize_model("Model3") == "MODEL 3"
    assert canonicalize_model("IONIQ5") == "IONIQ 5"
    assert canonicalize_model("Mustang Mach E") == "MUSTANG MACH-E"


def test_canonicalize_model_epa_ev_guard() -> None:
    # Shared ICE/EV baseModels MUST be guarded when atvType == "EV"
    assert canonicalize_model("Blazer EV AWD", base_model="Blazer", atv_type="EV") == "BLAZER EV"
    assert canonicalize_model("Equinox EV FWD", base_model="Equinox", atv_type="EV") == "EQUINOX EV"
    assert canonicalize_model("Silverado EV 2WT", base_model="Silverado", atv_type="EV") == "SILVERADO EV"
    # ICE Blazer stays BLAZER
    assert canonicalize_model("Blazer AWD", base_model="Blazer", atv_type="") == "BLAZER"
    # Bolt EV / Bolt EUV must NOT double-append EV
    assert canonicalize_model("Bolt EV", base_model="Bolt EV", atv_type="EV") == "BOLT EV"
    assert canonicalize_model("Bolt EUV", base_model="Bolt EUV", atv_type="EV") == "BOLT EUV"


def test_canonicalize_vehicle_and_vpic_merge() -> None:
    v1 = canonicalize_vehicle("Ford Motor Company", "F 150", 2022)
    assert v1 is not None
    assert v1.vehicle_key == "FORD|F-150|2022"

    v2 = canonicalize_vehicle("Toyota", "Camry", "2023")
    assert v2 is not None
    assert v2.vehicle_key == "TOYOTA|CAMRY|2023"

    # Runtime vPIC: Model + Series merge & 11-char VIN ErrorCode "6"
    vpic_ok = canonicalize_vpic_record(
        {
            "ErrorCode": "6",
            "Make": "CHEVROLET",
            "Model": "Silverado",
            "Series": "1500",
            "ModelYear": "2023",
        }
    )
    assert vpic_ok is not None
    assert vpic_ok.vehicle_key == "CHEVROLET|SILVERADO 1500|2023"

    # Fatal vPIC ErrorCode "1,7,400" must be rejected
    vpic_bad = canonicalize_vpic_record(
        {
            "ErrorCode": "1,7,400",
            "Make": "FORD",
            "Model": "F-150",
            "Series": "",
            "ModelYear": "2022",
        }
    )
    assert vpic_bad is None


# ---------------------------------------------------------------------------
# Unit tests: Component Hierarchy
# ---------------------------------------------------------------------------


def test_canonicalize_component() -> None:
    c1 = canonicalize_component("FORWARD COLLISION AVOIDANCE: WARNINGS")
    assert c1 is not None
    assert c1.l1 == "FORWARD COLLISION AVOIDANCE"
    assert c1.l2 == "WARNINGS"
    assert c1.component_id == "FORWARD_COLLISION_AVOIDANCE__WARNINGS"
    assert c1.is_unknown is False

    # L1-only (85.8% of complaints)
    c2 = canonicalize_component("  SERVICE BRAKES  ")
    assert c2 is not None
    assert c2.l1 == "SERVICE BRAKES"
    assert c2.l2 is None
    assert c2.component_id == "SERVICE_BRAKES"
    assert c2.is_unknown is False

    # Multi-level (3 levels)
    c3 = canonicalize_component("FUEL SYSTEM, GASOLINE : DELIVERY : FUEL PUMP")
    assert c3 is not None
    assert c3.levels == ("FUEL SYSTEM, GASOLINE", "DELIVERY", "FUEL PUMP")
    assert c3.component_id == "FUEL_SYSTEM_GASOLINE__DELIVERY"

    # UNKNOWN OR OTHER hub flag
    c4 = canonicalize_component("UNKNOWN OR OTHER")
    assert c4 is not None
    assert c4.is_unknown is True
    assert c4.component_id == "UNKNOWN_OR_OTHER"


# ---------------------------------------------------------------------------
# Unit tests: Campaign ID Normalization
# ---------------------------------------------------------------------------


def test_canonicalize_campaign_id() -> None:
    c6 = canonicalize_campaign_id("24V031")
    c9 = canonicalize_campaign_id("24V031000")
    ch = canonicalize_campaign_id("24V-031")
    assert c6 == c9 == ch
    assert c6 is not None
    assert c6.campaign_id == "24V-031"
    assert c6.campaign_id_9 == "24V031000"

    assert canonicalize_campaign_id("22E045") is not None
    assert canonicalize_campaign_id("") is None
    assert canonicalize_campaign_id("INVALID") is None


# ---------------------------------------------------------------------------
# Unit tests: Investigation Derived Fields
# ---------------------------------------------------------------------------


def test_derive_investigation_fields() -> None:
    m_open = derive_investigation_fields("PE24001", "")
    assert m_open is not None
    assert m_open.inv_type == "PE"
    assert m_open.status == "OPEN"

    m_closed = derive_investigation_fields("EA22003", "20240515")
    assert m_closed is not None
    assert m_closed.inv_type == "EA"
    assert m_closed.status == "CLOSED"


# ---------------------------------------------------------------------------
# Unit tests: SAE J2012 DTC Taxonomy
# ---------------------------------------------------------------------------


def test_derive_dtc_taxonomy() -> None:
    t1 = derive_dtc_taxonomy("P0301")
    assert t1 is not None
    assert (t1.system, t1.scope, t1.subsystem) == ("Powertrain", "Generic", "Ignition-Misfire")

    t2 = derive_dtc_taxonomy("P0A80")
    assert t2 is not None
    assert (t2.system, t2.scope, t2.subsystem) == ("Powertrain", "Generic", "Hybrid-EV")

    t3 = derive_dtc_taxonomy("P1456")
    assert t3 is not None
    assert (t3.system, t3.scope) == ("Powertrain", "OEM")

    t4 = derive_dtc_taxonomy("U0100")
    assert t4 is not None
    assert (t4.system, t4.scope) == ("Network", "Generic")


# ---------------------------------------------------------------------------
# Real Rawdata Verification Tests (Section 3.3 Quality Checks)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip").is_file()
    or not (DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip").is_file(),
    reason="Real INV/RCL rawdata not present",
)
def test_real_inv_to_rcl_normalized_join_rate() -> None:
    """Verify §3.3 claim: normalizing 6-char & 9-char CAMPNO lifts PoC INV->RCL join to ~100%."""
    rcl_rows, _ = parse_recalls(
        DEFAULT_RAWDATA_DIR / "recalls" / "FLAT_RCL_POST_2010.zip",
        apply_scope_filter=False,
    )
    inv_rows, _ = parse_investigations(
        DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip",
        apply_scope_filter=True,
    )

    rcl_raw_set = {r["campno"] for r in rcl_rows if r["campno"]}
    rcl_norm_set = {
        c.campaign_id
        for r in rcl_rows
        if (c := canonicalize_campaign_id(r["campno"])) is not None
    }

    inv_campnos = {r["campno"] for r in inv_rows if r["campno"]}
    assert len(inv_campnos) > 0

    raw_matched = sum(1 for c in inv_campnos if c in rcl_raw_set)
    norm_matched = sum(
        1
        for c in inv_campnos
        if (norm := canonicalize_campaign_id(c)) is not None and norm.campaign_id in rcl_norm_set
    )

    raw_rate = raw_matched / len(inv_campnos)
    norm_rate = norm_matched / len(inv_campnos)
    assert raw_rate < 0.50, f"Expected raw join rate < 50%, got {raw_rate:.1%}"
    assert norm_rate >= 0.98, f"Expected normalized join rate >= 98%, got {norm_rate:.1%}"

    # Verify 100% of in-scope investigations derive a known inv_type and valid status
    for r in inv_rows:
        meta = derive_investigation_fields(r["action_number"], r["cdate_iso"])
        assert meta is not None
        assert meta.inv_type in VALID_INV_TYPES
        assert meta.status in {"OPEN", "CLOSED"}


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "dtc" / "obdex_generic.min.json").is_file(),
    reason="Real OBDex DTC rawdata not present",
)
def test_real_obdex_all_9533_dtc_taxonomy() -> None:
    """Verify all 9,533 OBDex codes derive deterministic SAE J2012 taxonomy."""
    dtc_rows, stats = parse_obdex_dtcs(DEFAULT_RAWDATA_DIR / "dtc" / "obdex_generic.min.json")
    assert stats.rows_kept == 9533
    for row in dtc_rows:
        tax = derive_dtc_taxonomy(row["code"])
        assert tax is not None, f"Failed DTC taxonomy for {row['code']}"
        assert tax.system in {"Powertrain", "Chassis", "Body", "Network"}
        assert tax.scope in {"Generic", "OEM"}
        assert tax.subsystem


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "epa" / "vehicles.csv.zip").is_file(),
    reason="Real EPA rawdata not present",
)
def test_real_epa_ev_guard_vehicle_keys() -> None:
    """Verify EV-guarded EPA canonicalization separates BLAZER EV / EQUINOX EV / SILVERADO EV."""
    epa_rows, _ = parse_epa_vehicles(
        DEFAULT_RAWDATA_DIR / "epa" / "vehicles.csv.zip",
        apply_scope_filter=True,
    )
    keys = {
        v.vehicle_key
        for r in epa_rows
        if (
            v := canonicalize_vehicle(
                r["make_raw"],
                r["model_raw"],
                r["model_year"],
                base_model=r["base_model"],
                atv_type=r["atv_type"],
            )
        )
        is not None
    }
    assert any(k.startswith("CHEVROLET|BLAZER EV|") for k in keys)
    assert any(k.startswith("CHEVROLET|BLAZER|") for k in keys)
    assert any(k.startswith("CHEVROLET|EQUINOX EV|") for k in keys)
    assert any(k.startswith("CHEVROLET|SILVERADO EV|") for k in keys)
