"""Sprint 8 offline unit tests for Gold Knowledge Graph builder and joins."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from ingestion.build_graph_gold import build_graph_gold_artifacts
from ingestion.graph_joins import (
    build_dtc_component_edges,
    build_inv_recall_edges,
    build_manufacturer_nodes,
    build_powertrain_edges,
    build_vehicle_defect_stats_edges,
    build_vehicle_nodes_from_epa_and_nhtsa,
    validate_graph_referential_integrity,
)
from ingestion.graph_schema import (
    ALL_GRAPH_TABLE_SCHEMAS,
    AURADB_MAX_NODES,
    AURADB_MAX_RELATIONSHIPS,
    EDGE_TABLE_SCHEMAS,
    NODE_TABLE_SCHEMAS,
)


# ---------------------------------------------------------------------------
# Helpers for synthetic fixtures
# ---------------------------------------------------------------------------


def _empty_graph() -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    nodes = {k: [] for k in NODE_TABLE_SCHEMAS}
    edges = {k: [] for k in EDGE_TABLE_SCHEMAS}
    return nodes, edges


# ---------------------------------------------------------------------------
# 1. G8a & G8b Powertrain Edges + B7 Vehicle Nodes (EV Guard)
# ---------------------------------------------------------------------------


def test_vehicle_nodes_ev_guard_and_rollup() -> None:
    epa_rows = [
        # ICE Blazer
        {
            "make_raw": "Chevrolet",
            "model_raw": "Blazer AWD",
            "base_model": "Blazer",
            "model_year": 2024,
            "vclass": "Standard Sport Utility Vehicle 4WD",
            "drive": "All-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 6,
            "displ": 3.6,
            "ev_motor": None,
            "comb08": 21,
        },
        # ICE Blazer 2nd trim (different mpg/drive)
        {
            "make_raw": "Chevrolet",
            "model_raw": "Blazer FWD",
            "base_model": "Blazer",
            "model_year": 2024,
            "vclass": "Standard Sport Utility Vehicle 2WD",
            "drive": "Front-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 4,
            "displ": 2.0,
            "ev_motor": None,
            "comb08": 25,
        },
        # EV Blazer (must NOT collide with ICE Blazer)
        {
            "make_raw": "Chevrolet",
            "model_raw": "Blazer EV AWD",
            "base_model": "Blazer",
            "model_year": 2024,
            "vclass": "Standard Sport Utility Vehicle 4WD",
            "drive": "All-Wheel Drive",
            "fuel_type1": "Electricity",
            "atv_type": "EV",
            "cylinders": None,
            "displ": None,
            "ev_motor": "215 kW AC Induction",
            "comb08": 96,
        },
    ]

    nodes = build_vehicle_nodes_from_epa_and_nhtsa(
        epa_rows,
        nhtsa_vehicle_keys=["FORD|F-150|2022"],
    )
    by_key = {n["vehicle_key"]: n for n in nodes}

    assert "CHEVROLET|BLAZER|2024" in by_key
    assert "CHEVROLET|BLAZER EV|2024" in by_key
    assert "FORD|F-150|2022" in by_key

    ice = by_key["CHEVROLET|BLAZER|2024"]
    assert ice["is_ev_available"] is False
    assert ice["mpg_comb_min"] == 21
    assert ice["mpg_comb_max"] == 25
    assert len(ice["powertrain_signatures"]) == 2

    ev = by_key["CHEVROLET|BLAZER EV|2024"]
    assert ev["is_ev_available"] is True
    assert ev["mpg_comb_min"] == 96
    assert ev["fuel_types"] == ["Electricity"]

    nhtsa_only = by_key["FORD|F-150|2022"]
    assert nhtsa_only["mpg_comb_min"] is None
    assert nhtsa_only["vclasses"] == []


def test_powertrain_edges_g8a_ice_and_g8b_ev_invariants() -> None:
    epa_rows = [
        # G8a ICE pair within 2 years (should match)
        {
            "make_raw": "Toyota",
            "model_raw": "Camry",
            "base_model": "Camry",
            "model_year": 2022,
            "drive": "Front-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 4,
            "displ": 2.5,
            "ev_motor": None,
        },
        {
            "make_raw": "Toyota",
            "model_raw": "RAV4",
            "base_model": "RAV4",
            "model_year": 2024,  # |2024 - 2022| == 2 -> allowed
            "drive": "Front-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 4,
            "displ": 2.5,
            "ev_motor": None,
        },
        # Same powertrain but 3 years away from Camry 2022 -> should NOT match Camry 2022,
        # but WILL match RAV4 2024 (|2025 - 2024| == 1)
        {
            "make_raw": "Toyota",
            "model_raw": "Highlander",
            "base_model": "Highlander",
            "model_year": 2025,
            "drive": "Front-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 4,
            "displ": 2.5,
            "ev_motor": None,
        },
        # Same model different year -> MUST NOT self-link (model_a != model_b)
        {
            "make_raw": "Toyota",
            "model_raw": "Camry",
            "base_model": "Camry",
            "model_year": 2023,
            "drive": "Front-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 4,
            "displ": 2.5,
            "ev_motor": None,
        },
        # G8b EV pair WITH ev_motor -> should match
        {
            "make_raw": "Chevrolet",
            "model_raw": "Blazer EV AWD",
            "base_model": "Blazer",
            "model_year": 2024,
            "drive": "All-Wheel Drive",
            "fuel_type1": "Electricity",
            "atv_type": "EV",
            "cylinders": None,
            "displ": None,
            "ev_motor": "215 kW AC Induction",
        },
        {
            "make_raw": "Chevrolet",
            "model_raw": "Equinox EV AWD",
            "base_model": "Equinox",
            "model_year": 2024,
            "drive": "All-Wheel Drive",
            "fuel_type1": "Electricity",
            "atv_type": "EV",
            "cylinders": None,
            "displ": None,
            "ev_motor": "215 kW AC Induction",
        },
        # ICE Blazer must NOT collide with EV Blazer or Equinox EV
        {
            "make_raw": "Chevrolet",
            "model_raw": "Blazer AWD",
            "base_model": "Blazer",
            "model_year": 2024,
            "drive": "All-Wheel Drive",
            "fuel_type1": "Regular Gasoline",
            "atv_type": None,
            "cylinders": 6,
            "displ": 3.6,
            "ev_motor": None,
        },
        # EVs WITHOUT ev_motor -> MUST NOT match (prevents false cross-platform EV edges)
        {
            "make_raw": "Ford",
            "model_raw": "Mustang Mach-E AWD",
            "base_model": "Mustang Mach-E",
            "model_year": 2023,
            "drive": "All-Wheel Drive",
            "fuel_type1": "Electricity",
            "atv_type": "EV",
            "cylinders": None,
            "displ": None,
            "ev_motor": None,
        },
        {
            "make_raw": "Ford",
            "model_raw": "F-150 Lightning 4WD",
            "base_model": "F-150 Lightning",
            "model_year": 2023,
            "drive": "All-Wheel Drive",
            "fuel_type1": "Electricity",
            "atv_type": "EV",
            "cylinders": None,
            "displ": None,
            "ev_motor": None,
        },
    ]

    edges = build_powertrain_edges(epa_rows)

    # Every edge obeys vehicle_a < vehicle_b and year gap <= 2
    for edge in edges:
        assert edge["vehicle_a"] < edge["vehicle_b"]
        ya = int(edge["vehicle_a"].split("|")[-1])
        yb = int(edge["vehicle_b"].split("|")[-1])
        assert abs(ya - yb) <= 2

    pairs = {(e["vehicle_a"], e["vehicle_b"], e["powertrain_kind"]) for e in edges}

    # G8a expected matches
    assert ("TOYOTA|CAMRY|2022", "TOYOTA|RAV4|2024", "ice_hybrid") in pairs
    assert ("TOYOTA|HIGHLANDER|2025", "TOYOTA|RAV4|2024", "ice_hybrid") in pairs
    # Camry 2022 & Highlander 2025 are 3 years apart -> excluded
    assert ("TOYOTA|CAMRY|2022", "TOYOTA|HIGHLANDER|2025", "ice_hybrid") not in pairs
    # Same-model Camry 2022 & Camry 2023 -> excluded
    assert ("TOYOTA|CAMRY|2022", "TOYOTA|CAMRY|2023", "ice_hybrid") not in pairs

    # G8b expected EV match
    assert ("CHEVROLET|BLAZER EV|2024", "CHEVROLET|EQUINOX EV|2024", "ev") in pairs
    # ICE Blazer never collides with EV Blazer or Equinox EV
    assert not any("CHEVROLET|BLAZER|2024" in (e["vehicle_a"], e["vehicle_b"]) for e in edges)
    # Null evMotor Ford EVs never create false edges
    assert not any("FORD|" in e["vehicle_a"] for e in edges)


# ---------------------------------------------------------------------------
# 2. G2 EDGES_VEHICLE_DEFECT_STATS Aggregation Math
# ---------------------------------------------------------------------------


def test_vehicle_defect_stats_g2_aggregation_and_unknown_exclusion() -> None:
    deduped_complaints = [
        {
            "odino": "1001",
            "vehicle_key": "HONDA|CR-V|2021",
            "component_ids": ["SERVICE_BRAKES", "UNKNOWN_OR_OTHER"],
            "crash": True,
            "fire": False,
            "injured": 2,
            "deaths": 0,
            "vehicles_towed": True,
            "medical_attn": True,
            "miles": 20000,
            "mileage_valid": True,
            "event_date_int": 20240115,
        },
        {
            "odino": "1002",
            "vehicle_key": "HONDA|CR-V|2021",
            "component_ids": ["SERVICE_BRAKES"],
            "crash": False,
            "fire": True,
            "injured": 0,
            "deaths": 1,
            "vehicles_towed": False,
            "medical_attn": False,
            "miles": 40000,
            "mileage_valid": True,
            "event_date_int": 20240620,
        },
        # Zero mileage (invalid) must be excluded from avg_mileage_valid
        {
            "odino": "1003",
            "vehicle_key": "HONDA|CR-V|2021",
            "component_ids": ["SERVICE_BRAKES"],
            "crash": False,
            "fire": False,
            "injured": None,
            "deaths": None,
            "vehicles_towed": False,
            "medical_attn": False,
            "miles": 0,
            "mileage_valid": False,
            "event_date_int": 20240310,
        },
        # Complaint with ONLY invalid mileage -> avg_mileage_valid should be None
        {
            "odino": "1004",
            "vehicle_key": "HONDA|CR-V|2021",
            "component_ids": ["ELECTRICAL_SYSTEM"],
            "crash": False,
            "fire": False,
            "injured": 0,
            "deaths": 0,
            "vehicles_towed": False,
            "medical_attn": False,
            "miles": None,
            "mileage_valid": False,
            "event_date_int": 20240501,
        },
    ]

    edges = build_vehicle_defect_stats_edges(deduped_complaints)
    by_comp = {e["component_id"]: e for e in edges}

    # UNKNOWN_OR_OTHER must be excluded
    assert "UNKNOWN_OR_OTHER" not in by_comp
    assert set(by_comp.keys()) == {"SERVICE_BRAKES", "ELECTRICAL_SYSTEM"}

    brakes = by_comp["SERVICE_BRAKES"]
    assert brakes["complaint_count"] == 3
    assert brakes["crash_count"] == 1
    assert brakes["fire_count"] == 1
    assert brakes["injury_count"] == 2
    assert brakes["death_count"] == 1
    assert brakes["towed_count"] == 1
    assert brakes["medical_attn_count"] == 1
    assert brakes["avg_mileage_valid"] == pytest.approx(30000.0)
    assert brakes["latest_complaint_date"] == 20240620

    elec = by_comp["ELECTRICAL_SYSTEM"]
    assert elec["complaint_count"] == 1
    assert elec["avg_mileage_valid"] is None


# ---------------------------------------------------------------------------
# 3. G5 INV -> RCL Normalized Campaign ID Join
# ---------------------------------------------------------------------------


def test_inv_recall_edges_g5_normalizes_6_and_9_char_campaign_ids() -> None:
    investigations = [
        {"action_number": "PE24001", "linked_campaign_ids": ["24V031"]},
        {"action_number": "EA24002", "campno": "24V031000"},
        {"action_number": "RQ24003", "linked_campaign_ids": ["24V-031", "99V-999"]},
    ]
    recall_ids = ["24V-031"]

    edges = build_inv_recall_edges(investigations, recall_ids)
    assert edges == [
        {"action_number": "EA24002", "campaign_id": "24V-031"},
        {"action_number": "PE24001", "campaign_id": "24V-031"},
        {"action_number": "RQ24003", "campaign_id": "24V-031"},
    ]


# ---------------------------------------------------------------------------
# 4. G7 DTC -> Component Mapping (SAE Taxonomy + OBDex Keywords)
# ---------------------------------------------------------------------------


def test_dtc_component_edges_g7_methods_and_confidence() -> None:
    component_nodes = [
        {"component_id": "ENGINE", "l1_category": "ENGINE", "l2_subcategory": None},
        {"component_id": "POWER_TRAIN", "l1_category": "POWER TRAIN", "l2_subcategory": None},
        {"component_id": "ELECTRICAL_SYSTEM", "l1_category": "ELECTRICAL SYSTEM", "l2_subcategory": None},
        {"component_id": "SERVICE_BRAKES", "l1_category": "SERVICE BRAKES", "l2_subcategory": None},
    ]
    dtc_records = [
        # Keyword match (spark plug / ignition coil -> ENGINE)
        {
            "code": "P0301",
            "affected_components": ["Spark Plug", "Ignition Coil"],
        },
        # Pure SAE taxonomy fallback (no affected_components -> P0700 Transmission -> POWER_TRAIN)
        {
            "code": "P0700",
            "affected_components": [],
        },
        # Network code U0100 -> ELECTRICAL_SYSTEM via SAE taxonomy
        {
            "code": "U0100",
            "affected_components": [],
        },
    ]

    edges = build_dtc_component_edges(dtc_records, component_nodes)
    by_code = {e["code"]: e for e in edges}

    assert by_code["P0301"]["component_id"] == "ENGINE"
    assert by_code["P0301"]["mapping_method"] == "keyword"
    assert 0.8 <= by_code["P0301"]["confidence"] <= 1.0

    assert by_code["P0700"]["component_id"] == "POWER_TRAIN"
    assert by_code["P0700"]["mapping_method"] == "sae_taxonomy"
    assert 0.5 <= by_code["P0700"]["confidence"] <= 0.9

    assert by_code["U0100"]["component_id"] == "ELECTRICAL_SYSTEM"
    assert by_code["U0100"]["mapping_method"] == "sae_taxonomy"


# ---------------------------------------------------------------------------
# 5. G10 Referential Integrity Gate & AuraDB Cap Gate
# ---------------------------------------------------------------------------


def test_referential_integrity_gate_passes_on_clean_tables() -> None:
    nodes, edges = _empty_graph()
    nodes["nodes_manufacturer"] = build_manufacturer_nodes(["FORD"])
    nodes["nodes_vehicle"] = [
        {
            "vehicle_key": "FORD|F-150|2022",
            "make": "FORD",
            "model": "F-150",
            "year": 2022,
            "vclasses": [],
            "fuel_types": [],
            "drive_types": [],
            "powertrain_signatures": [],
            "mpg_comb_min": None,
            "mpg_comb_max": None,
            "is_ev_available": False,
        }
    ]
    edges["edges_mfr_vehicle"] = [{"mfr_id": "FORD", "vehicle_key": "FORD|F-150|2022"}]

    report = validate_graph_referential_integrity(nodes, edges)
    assert report["referential_integrity_passed"] is True
    assert report["within_auradb_node_cap"] is True
    assert report["within_auradb_relationship_cap"] is True
    assert report["all_gates_passed"] is True
    assert report["auradb_max_nodes"] == AURADB_MAX_NODES
    assert report["auradb_max_relationships"] == AURADB_MAX_RELATIONSHIPS


def test_referential_integrity_gate_catches_dangling_edges_and_cap_breach() -> None:
    nodes, edges = _empty_graph()
    nodes["nodes_manufacturer"] = build_manufacturer_nodes(["FORD"])
    # Deliberately omit FORD|F-150|2022 from nodes_vehicle
    edges["edges_mfr_vehicle"] = [{"mfr_id": "FORD", "vehicle_key": "FORD|F-150|2022"}]

    report = validate_graph_referential_integrity(
        nodes, edges, max_nodes=0, max_relationships=0
    )
    assert report["referential_integrity_passed"] is False
    assert "edges_mfr_vehicle" in report["dangling_edges"]
    assert report["dangling_edges"]["edges_mfr_vehicle"]["missing_vehicle_key"] == 1
    assert report["within_auradb_node_cap"] is False
    assert report["within_auradb_relationship_cap"] is False
    assert report["all_gates_passed"] is False


# ---------------------------------------------------------------------------
# 6. End-to-End Synthetic Build producing all 18 Parquet files + Summary JSON
# ---------------------------------------------------------------------------


def test_build_graph_gold_artifacts_writes_18_parquets_and_summary(tmp_path: Path) -> None:
    raw_dir = tmp_path / "rawdata"
    out_dir = tmp_path / "gold_graph"
    (raw_dir / "dtc").mkdir(parents=True)

    # Minimal OBDex JSON fixture (other raw folders absent -> gracefully produces empty typed Parquets)
    (raw_dir / "dtc" / "obdex_generic.min.json").write_text(
        json.dumps(
            [
                {
                    "code": "P0301",
                    "category": "Powertrain",
                    "title": {"en": "Cylinder 1 Misfire Detected"},
                    "description": {"en": "Misfire in cylinder 1"},
                    "affected_components": ["Spark Plug"],
                    "symptoms": ["Rough idle"],
                }
            ]
        ),
        encoding="utf-8",
    )

    summary = build_graph_gold_artifacts(rawdata_dir=raw_dir, output_dir=out_dir)

    assert summary["quality_gates"]["referential_integrity_passed"] is True
    assert summary["quality_gates"]["all_gates_passed"] is True
    assert summary["node_counts"]["nodes_manufacturer"] == 8
    assert summary["node_counts"]["nodes_dtc"] == 1

    # Verify all 18 Parquet files exist and match their exact PyArrow schemas
    assert (out_dir / "graph_build_summary.json").is_file()
    for table_name, expected_schema in ALL_GRAPH_TABLE_SCHEMAS.items():
        pq_path = out_dir / f"{table_name}.parquet"
        assert pq_path.is_file(), f"Missing {pq_path}"
        table = pq.read_table(pq_path)
        assert table.schema.equals(expected_schema), f"Schema mismatch for {table_name}"
