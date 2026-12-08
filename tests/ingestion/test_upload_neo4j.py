"""Sprint 9 offline unit tests for Neo4j AuraDB schema constraints & bulk loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from neo4j.exceptions import ServiceUnavailable

from ingestion.graph_schema import ALL_GRAPH_TABLE_SCHEMAS
from ingestion.neo4j_schema import (
    ALL_LOAD_SPECS,
    CONSTRAINTS_AND_INDEXES,
    EDGE_LOAD_SPECS,
    NODE_LOAD_SPECS,
    SECONDARY_INDEXES,
    UNIQUE_CONSTRAINTS,
)
from ingestion.parsers import write_records_parquet
from ingestion.upload_neo4j import (
    load_table_batches,
    mask_secret,
    upload_graph_to_neo4j,
)


# ---------------------------------------------------------------------------
# Mock Neo4j Driver / Session / Transaction
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, count_value: int = 0) -> None:
        self._count_value = count_value

    def consume(self) -> None:
        return None

    def single(self) -> dict[str, int]:
        return {"cnt": self._count_value}


class _FakeTx:
    def __init__(self, session: "_FakeSession") -> None:
        self._session = session

    def run(self, query: str, **params: Any) -> _FakeResult:
        self._session.events.append(("write", query, params))
        return _FakeResult()


class _FakeSession:
    def __init__(self, count_map: dict[str, int] | None = None) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []
        self.count_map = count_map or {}

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def run(self, query: str, **params: Any) -> _FakeResult:
        self.events.append(("run", query, params))
        # Return configured count for verification MATCH queries
        for name, cnt in self.count_map.items():
            if f":{name})" in query or f":{name}]" in query:
                return _FakeResult(cnt)
        return _FakeResult(0)

    def execute_write(self, fn: Any) -> None:
        tx = _FakeTx(self)
        fn(tx)


class _FakeDriver:
    def __init__(self, count_map: dict[str, int] | None = None) -> None:
        self.session_obj = _FakeSession(count_map=count_map)
        self.verified = False
        self.closed = False

    def verify_connectivity(self) -> None:
        self.verified = True

    def session(self, database: str = "neo4j") -> _FakeSession:
        _ = database
        return self.session_obj

    def close(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# Synthetic 18-Parquet Gold Graph Directory Fixture
# ---------------------------------------------------------------------------


def _build_synthetic_graph_dir(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    rows_by_table: dict[str, list[dict[str, Any]]] = {
        k: [] for k in ALL_GRAPH_TABLE_SCHEMAS
    }
    rows_by_table["nodes_manufacturer"] = [
        {"mfr_id": "FORD", "name_canonical": "Ford", "raw_aliases": ["FORD"]},
        {"mfr_id": "TOYOTA", "name_canonical": "Toyota", "raw_aliases": ["TOYOTA"]},
    ]
    rows_by_table["nodes_vehicle"] = [
        {
            "vehicle_key": f"FORD|F-150|{yr}",
            "make": "FORD",
            "model": "F-150",
            "year": yr,
            "vclasses": ["Standard Pickup Trucks 4WD"],
            "fuel_types": ["Regular Gasoline"],
            "drive_types": ["4-Wheel Drive"],
            "powertrain_signatures": ["FORD|6cyl|3.5L|Regular Gasoline|4-Wheel Drive"],
            "mpg_comb_min": 20,
            "mpg_comb_max": 22,
            "is_ev_available": False,
        }
        for yr in (2020, 2021, 2022, 2023, 2024)
    ]
    rows_by_table["nodes_component"] = [
        {
            "component_id": "ENGINE",
            "name_canonical": "ENGINE",
            "l1_category": "ENGINE",
            "l2_subcategory": None,
        }
    ]
    rows_by_table["nodes_recall"] = [
        {
            "campaign_id": "24V-031",
            "campaign_id_9": "24V031000",
            "mfg_camp_no": "24S01",
            "report_date": "2024-01-15",
            "units_affected": 1000,
            "influenced_by": "MFR",
            "do_not_drive": False,
            "park_outside": False,
            "completion_rate_pct": 50.0,
            "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=24V031000",
            "subject": "Engine stall",
            "defect_summary": "Defect",
            "consequence": "Consequence",
            "remedy": "Remedy",
            "mfr_part_numbers": [],
        }
    ]
    rows_by_table["nodes_investigation"] = [
        {
            "action_number": "PE24001",
            "inv_type": "PE",
            "status": "CLOSED",
            "open_date": "2024-01-01",
            "close_date": "2024-06-01",
            "subject": "Engine stall",
            "summary": "Summary",
        }
    ]
    rows_by_table["nodes_tsb"] = [
        {
            "nhtsa_id": "10203040",
            "tsb_doc_id": "TSB-24-01",
            "comm_type": "Service Bulletin",
            "date_added": "2024-02-01",
            "mfr_comm_date": "2024-01-20",
            "mfr_campaign_sw_id": None,
            "pdf_url": "https://static.nhtsa.gov/odi/tsbs/2024/MC-10203040-0001.pdf",
            "summary_short": "Update PCM software",
        }
    ]
    rows_by_table["nodes_dtc"] = [
        {
            "code": "P0301",
            "title": "Cylinder 1 Misfire",
            "description": "Misfire detected",
            "system": "Powertrain",
            "scope": "Generic",
            "subsystem": "Ignition-Misfire",
            "affected_components": ["Spark Plug"],
            "symptoms": ["Rough idle"],
        }
    ]
    rows_by_table["edges_mfr_vehicle"] = [
        {"mfr_id": "FORD", "vehicle_key": f"FORD|F-150|{yr}"}
        for yr in (2020, 2021, 2022, 2023, 2024)
    ]
    rows_by_table["edges_recall_vehicle"] = [
        {"campaign_id": "24V-031", "vehicle_key": "FORD|F-150|2022"}
    ]
    rows_by_table["edges_inv_recall"] = [
        {"action_number": "PE24001", "campaign_id": "24V-031"}
    ]
    rows_by_table["edges_dtc_component"] = [
        {
            "code": "P0301",
            "component_id": "ENGINE",
            "mapping_method": "keyword",
            "confidence": 0.88,
        }
    ]

    for table_name, schema in ALL_GRAPH_TABLE_SCHEMAS.items():
        write_records_parquet(
            rows_by_table[table_name],
            base / f"{table_name}.parquet",
            schema=schema,
        )

    summary = {
        "node_counts": {s.table_name: len(rows_by_table[s.table_name]) for s in NODE_LOAD_SPECS},
        "edge_counts": {s.table_name: len(rows_by_table[s.table_name]) for s in EDGE_LOAD_SPECS},
    }
    (base / "graph_build_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return base


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_schema_specs_have_7_constraints_4_indexes_and_idempotent_cypher() -> None:
    assert len(UNIQUE_CONSTRAINTS) == 7
    assert len(SECONDARY_INDEXES) == 4
    assert len(CONSTRAINTS_AND_INDEXES) == 11
    assert len(NODE_LOAD_SPECS) == 7
    assert len(EDGE_LOAD_SPECS) == 11

    for ddl in CONSTRAINTS_AND_INDEXES:
        assert "IF NOT EXISTS" in ddl

    for spec in ALL_LOAD_SPECS:
        assert "UNWIND $rows AS row" in spec.cypher
        assert "MERGE " in spec.cypher


def test_upload_ordering_ddl_then_nodes_then_edges_and_batching(tmp_path: Path) -> None:
    graph_dir = _build_synthetic_graph_dir(tmp_path / "gold_graph")
    count_map = {
        "Manufacturer": 2,
        "Vehicle": 5,
        "Component": 1,
        "Recall": 1,
        "Investigation": 1,
        "TSB": 1,
        "DTC": 1,
        "PRODUCES": 5,
        "AFFECTS": 1,
        "LED_TO": 1,
        "MAPS_TO_COMPONENT": 1,
    }
    fake_driver = _FakeDriver(count_map=count_map)

    summary = upload_graph_to_neo4j(
        graph_dir=graph_dir,
        password="super-secret-password",
        batch_size=2,
        driver=fake_driver,
    )

    assert fake_driver.verified is True
    assert summary["ddl_applied"] == 11
    assert summary["password"] == "***"
    assert "super-secret-password" not in json.dumps(summary)
    assert summary["verification"]["passed"] is True

    # Verify batch splitting: 5 vehicles with batch_size=2 -> 3 batches (2, 2, 1)
    assert summary["node_stats"]["nodes_vehicle"] == {"rows": 5, "batches": 3}
    assert summary["edge_stats"]["edges_mfr_vehicle"] == {"rows": 5, "batches": 3}

    # Verify strict execution order: all 11 DDL -> all node writes -> all edge writes
    events = fake_driver.session_obj.events
    ddl_indices = [
        i for i, (kind, q, _) in enumerate(events)
        if kind == "run" and q.startswith("CREATE ")
    ]
    node_write_indices = [
        i for i, (kind, q, _) in enumerate(events)
        if kind == "write" and any(q == s.cypher for s in NODE_LOAD_SPECS)
    ]
    edge_write_indices = [
        i for i, (kind, q, _) in enumerate(events)
        if kind == "write" and any(q == s.cypher for s in EDGE_LOAD_SPECS)
    ]

    assert len(ddl_indices) == 11
    assert max(ddl_indices) < min(node_write_indices)
    assert max(node_write_indices) < min(edge_write_indices)

    # Verify every write batch uses UNWIND $rows + MERGE and respects batch_size <= 2
    for kind, query, params in events:
        if kind == "write":
            assert "UNWIND $rows AS row" in query
            assert "MERGE " in query
            assert 1 <= len(params["rows"]) <= 2


def test_dry_run_makes_zero_network_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph_dir = _build_synthetic_graph_dir(tmp_path / "gold_graph")

    def _forbid_driver(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("GraphDatabase.driver must NOT be called in --dry-run")

    monkeypatch.setattr("ingestion.upload_neo4j.GraphDatabase.driver", _forbid_driver)
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)

    summary = upload_graph_to_neo4j(graph_dir=graph_dir, batch_size=2, dry_run=True)

    assert summary["mode"] == "dry_run"
    assert summary["constraints_and_indexes_count"] == 11
    assert summary["total_nodes"] == 12
    assert summary["total_relationships"] == 8
    assert len(summary["load_plan"]) == 18


def test_verify_only_detects_mismatch(tmp_path: Path) -> None:
    graph_dir = _build_synthetic_graph_dir(tmp_path / "gold_graph")
    # Deliberately report 0 vehicles in live Neo4j -> should flag mismatch
    fake_driver = _FakeDriver(count_map={"Manufacturer": 2, "Vehicle": 0})

    summary = upload_graph_to_neo4j(
        graph_dir=graph_dir,
        verify_only=True,
        driver=fake_driver,
    )

    assert summary["mode"] == "verify_only"
    assert summary["verification"]["passed"] is False
    mismatch_tables = {m["table"] for m in summary["verification"]["mismatches"]}
    assert "nodes_vehicle" in mismatch_tables


def test_load_table_batches_retries_transient_error(tmp_path: Path) -> None:
    graph_dir = _build_synthetic_graph_dir(tmp_path / "gold_graph")
    spec = NODE_LOAD_SPECS[0]  # nodes_manufacturer (2 rows)

    class _FlakySession:
        def __init__(self) -> None:
            self.attempts = 0

        def execute_write(self, fn: Any) -> None:
            self.attempts += 1
            if self.attempts == 1:
                raise ServiceUnavailable("Transient AuraDB hiccup")
            fn(_FakeTx(_FakeSession()))

    flaky = _FlakySession()
    rows, batches = load_table_batches(
        flaky,
        spec,
        graph_dir / spec.filename,
        batch_size=10,
        max_retries=2,
        base_backoff_seconds=0.0,
    )
    assert rows == 2
    assert batches == 1
    assert flaky.attempts == 2


def test_mask_secret_never_returns_plaintext() -> None:
    assert mask_secret("my-secret-pw") == "***"
    assert mask_secret("") == "<unset>"
    assert mask_secret(None) == "<unset>"
