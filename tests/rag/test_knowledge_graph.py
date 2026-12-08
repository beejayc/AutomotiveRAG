"""Sprint 10 offline test suite: Cypher Guardrails, Neo4jGraphRetriever, Config & Schemas."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from rag.config import RagSettings
from rag.retrieval import (
    Neo4jGraphRetriever,
    RetrieverAdapter,
    UnsafeCypherError,
    validate_readonly_cypher,
)
from rag.schemas import ChatResponse, GraphRelationship, SubQuery


# ---------------------------------------------------------------------------
# Mock Async Neo4j Driver & Fast LLM
# ---------------------------------------------------------------------------


class _FakeAsyncResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def data(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _FakeAsyncTx:
    def __init__(self, driver: "_FakeAsyncDriver") -> None:
        self._driver = driver

    async def run(self, query: str, **params: Any) -> _FakeAsyncResult:
        self._driver.executed_queries.append((query, params))
        return _FakeAsyncResult(self._driver.rows)


class _FakeAsyncSession:
    def __init__(self, driver: "_FakeAsyncDriver") -> None:
        self._driver = driver

    async def __aenter__(self) -> "_FakeAsyncSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def execute_read(self, fn: Any) -> list[dict[str, Any]]:
        self._driver.read_tx_count += 1
        return await fn(_FakeAsyncTx(self._driver))


class _FakeAsyncDriver:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []
        self.executed_queries: list[tuple[str, dict[str, Any]]] = []
        self.read_tx_count: int = 0

    def session(self, database: str = "neo4j") -> _FakeAsyncSession:
        _ = database
        return _FakeAsyncSession(self)


class _FakeFastLLM:
    def __init__(self, response_text: str) -> None:
        self._response_text = response_text
        self.calls: int = 0

    async def ainvoke(self, messages: Any) -> Any:
        _ = messages
        self.calls += 1
        return SimpleNamespace(content=self._response_text)


# ---------------------------------------------------------------------------
# 1. Cypher Read-Only Guardrail Suite (12+ Adversarial Tests)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_cypher",
    [
        "",
        "   ",
        "CREATE (n:Vehicle {vehicle_key: 'HACK'}) RETURN n",
        "MERGE (n:Vehicle {vehicle_key: 'HACK'}) RETURN n",
        "MATCH (n:Vehicle) DELETE n RETURN count(n)",
        "MATCH (n:Vehicle) DETACH DELETE n RETURN count(n)",
        "MATCH (n:Recall) SET n.do_not_drive = false RETURN n",
        "MATCH (n:Recall) REMOVE n.do_not_drive RETURN n",
        "DROP CONSTRAINT vehicle_key_unique",
        "CALL dbms.components() YIELD name RETURN name",
        "MATCH (n) CALL apoc.export.csv.all('x.csv', {}) YIELD file RETURN file",
        "LOAD CSV FROM 'file:///etc/passwd' AS row MATCH (n) RETURN row",
        "MATCH (n) FOREACH (x IN [1] | SET n.p = x) RETURN n",
        "MATCH (n:Vehicle) RETURN n; MATCH (m) DETACH DELETE m",
        "MATCH (n:Vehicle) /* benign */ DETACH /* hide */ DELETE n RETURN n",
        "MATCH (n:Vehicle) // comment\nDELETE n RETURN n",
        "RETURN 1",  # missing MATCH
        "MATCH (n:Vehicle)",  # missing RETURN
    ],
)
def test_cypher_guard_blocks_adversarial_and_write_queries(bad_cypher: str) -> None:
    with pytest.raises(UnsafeCypherError):
        validate_readonly_cypher(bad_cypher)


def test_cypher_guard_allows_valid_read_and_clamps_limit() -> None:
    # Appends LIMIT when omitted
    q1 = validate_readonly_cypher(
        "MATCH (v:Vehicle) WHERE v.make = 'FORD' RETURN v.vehicle_key",
        max_limit=15,
    )
    assert q1.endswith("LIMIT 15")

    # Clamps excessive LIMIT
    q2 = validate_readonly_cypher(
        "```cypher\nMATCH (r:Recall) WHERE r.subject <> 'DO NOT DELETE' RETURN r.campaign_id LIMIT 500\n```",
        max_limit=20,
    )
    assert q2.endswith("LIMIT 20")
    assert "DO NOT DELETE" in q2

    # Preserves smaller valid LIMIT
    q3 = validate_readonly_cypher(
        "MATCH (d:DTC) RETURN d.code LIMIT 5",
        max_limit=25,
    )
    assert q3.endswith("LIMIT 5")


# ---------------------------------------------------------------------------
# 2. 5-Template Retrieval Suite (Mocked Async Neo4j Driver)
# ---------------------------------------------------------------------------


def test_shared_powertrain_template_preserves_urgent_flags_and_relationships() -> None:
    driver = _FakeAsyncDriver(
        rows=[
            {
                "source_vehicle": "TOYOTA|CAMRY|2022",
                "peer_vehicle": "TOYOTA|RAV4|2022",
                "shared_signature": "TOYOTA|4cyl|2.5L|Regular Gasoline|Front-Wheel Drive",
                "powertrain_kind": "ice_hybrid",
                "campaign_id": "24V-123",
                "recall_subject": "Fuel pump failure",
                "defect_summary": "High pressure fuel pump may crack.",
                "consequence": "Fuel leak increases fire risk.",
                "remedy": "Dealer will replace fuel pump.",
                "do_not_drive": True,
                "park_outside": True,
                "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=24V123000",
                "report_date": "2024-03-10",
                "action_number": None,
                "inv_status": None,
                "inv_subject": None,
            }
        ]
    )
    retriever = Neo4jGraphRetriever(driver)
    assert isinstance(retriever, RetrieverAdapter)

    sq = SubQuery(
        id="sq-pt",
        query_text="Do sibling vehicles sharing powertrain with 2022 Toyota Camry have recalls?",
        datasource="knowledge_graph",
        graph_intent="shared_powertrain",
        vehicle_keys=["TOYOTA|CAMRY|2022"],
    )
    items = asyncio.run(retriever.retrieve(sq))

    assert len(items) == 1
    item = items[0]
    assert item.doc_type == "recall"
    assert item.source_authority == "official_safety"
    assert item.source_id == "24V-123"
    assert item.do_not_drive is True
    assert item.park_outside is True
    assert "DO NOT DRIVE" in item.text
    assert "TOYOTA|RAV4|2022" in item.text
    rel_types = {r.relationship for r in item.graph_relationships}
    assert rel_types == {"SHARES_POWERTRAIN_WITH", "AFFECTS"}
    assert driver.read_tx_count == 1


def test_investigation_lineage_template() -> None:
    driver = _FakeAsyncDriver(
        rows=[
            {
                "action_number": "PE24001",
                "inv_type": "PE",
                "status": "CLOSED",
                "open_date": "2024-01-12",
                "close_date": "2024-05-20",
                "inv_subject": "Loss of motive power",
                "campaign_id": "24V-031",
                "recall_subject": "Inverter software fault",
                "defect_summary": "Inverter may shut down.",
                "remedy": "OTA software update.",
                "do_not_drive": False,
                "park_outside": False,
                "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=24V031000",
                "report_date": "2024-05-15",
                "vehicle_keys": ["FORD|F-150|2022"],
                "component_ids": ["ELECTRICAL_SYSTEM"],
                "component_names": ["ELECTRICAL SYSTEM"],
            }
        ]
    )
    retriever = Neo4jGraphRetriever(driver)
    sq = SubQuery(
        id="sq-inv",
        query_text="What investigation led to recall 24V-031?",
        datasource="knowledge_graph",
        graph_intent="investigation_lineage",
        campaign_ids=["24V-031"],
    )
    items = asyncio.run(retriever.retrieve(sq))

    assert len(items) == 1
    item = items[0]
    assert item.doc_type == "recall"
    assert item.source_authority == "official_safety"
    assert item.source_id == "24V-031"
    assert "PE24001" in item.text
    assert any(
        r.relationship == "LED_TO" and r.source_id == "PE24001" and r.target_id == "24V-031"
        for r in item.graph_relationships
    )


def test_defect_stats_template_strictly_owner_report() -> None:
    driver = _FakeAsyncDriver(
        rows=[
            {
                "vehicle_key": "HONDA|CR-V|2021",
                "make": "HONDA",
                "model": "CR-V",
                "year": 2021,
                "component_id": "SERVICE_BRAKES",
                "component_name": "SERVICE BRAKES",
                "complaint_count": 82,
                "crash_count": 4,
                "fire_count": 1,
                "injury_count": 2,
                "death_count": 0,
                "towed_count": 7,
                "medical_attn_count": 1,
                "avg_mileage_valid": 31250.5,
                "latest_complaint_date": 20240901,
            }
        ]
    )
    retriever = Neo4jGraphRetriever(driver)
    sq = SubQuery(
        id="sq-ds",
        query_text="Top defect stats for 2021 Honda CR-V",
        datasource="knowledge_graph",
        graph_intent="defect_stats",
        vehicle_keys=["HONDA|CR-V|2021"],
    )
    items = asyncio.run(retriever.retrieve(sq))

    assert len(items) == 1
    item = items[0]
    assert item.doc_type == "complaint"
    assert item.source_authority == "owner_report"
    assert item.source_id == "graph:defect_stats:HONDA|CR-V|2021:SERVICE_BRAKES"
    assert item.crash_flag is True
    assert item.fire_flag is True
    assert "82 total complaints" in item.text
    assert item.graph_relationships[0].relationship == "HAS_DEFECT_STATS"


def test_dtc_component_bridge_template() -> None:
    driver = _FakeAsyncDriver(
        rows=[
            {
                "dtc_code": "P0301",
                "dtc_title": "Cylinder 1 Misfire Detected",
                "dtc_subsystem": "Ignition-Misfire",
                "component_id": "ENGINE",
                "component_name": "ENGINE",
                "mapping_method": "keyword",
                "confidence": 0.88,
                "campaign_id": "23V-456",
                "recall_subject": "Ignition coil short circuit",
                "defect_summary": "Coil may fail causing misfire.",
                "do_not_drive": False,
                "park_outside": False,
                "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=23V456000",
                "recall_vehicle_key": "FORD|F-150|2022",
                "tsb_nhtsa_id": None,
                "tsb_summary": None,
                "tsb_pdf_url": None,
                "tsb_vehicle_key": None,
            }
        ]
    )
    retriever = Neo4jGraphRetriever(driver)
    sq = SubQuery(
        id="sq-dtc",
        query_text="Recalls linked to P0301 on 2022 Ford F-150",
        datasource="knowledge_graph",
        graph_intent="dtc_component_bridge",
        dtc_codes=["P0301"],
        vehicle_keys=["FORD|F-150|2022"],
    )
    items = asyncio.run(retriever.retrieve(sq))

    assert len(items) == 1
    item = items[0]
    assert item.doc_type == "recall"
    assert item.source_id == "23V-456"
    assert item.dtc_codes == ["P0301"]
    assert {r.relationship for r in item.graph_relationships} == {
        "MAPS_TO_COMPONENT",
        "TARGETS_COMPONENT",
    }


def test_oem_safety_rollup_template() -> None:
    driver = _FakeAsyncDriver(
        rows=[
            {
                "mfr_id": "HYUNDAI",
                "vehicle_key": "HYUNDAI|TUCSON|2022",
                "campaign_id": "23V-651",
                "recall_subject": "ABS module fire risk",
                "defect_summary": "Brake fluid leak may cause electrical short.",
                "remedy": "Replace ABS fuse.",
                "units_affected": 500000,
                "do_not_drive": False,
                "park_outside": True,
                "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=23V651000",
                "report_date": "2023-09-22",
                "component_names": ["SERVICE BRAKES, HYDRAULIC"],
            }
        ]
    )
    retriever = Neo4jGraphRetriever(driver)
    sq = SubQuery(
        id="sq-oem",
        query_text="Hyundai park outside recalls",
        datasource="knowledge_graph",
        graph_intent="oem_safety_rollup",
        makes=["HYUNDAI"],
    )
    items = asyncio.run(retriever.retrieve(sq))

    assert len(items) == 1
    item = items[0]
    assert item.doc_type == "recall"
    assert item.source_authority == "official_safety"
    assert item.park_outside is True
    assert {r.relationship for r in item.graph_relationships} == {"PRODUCES", "AFFECTS"}


# ---------------------------------------------------------------------------
# 3. Hybrid Text-to-Cypher Fallback Suite
# ---------------------------------------------------------------------------


def test_custom_cypher_executes_valid_readonly_query() -> None:
    driver = _FakeAsyncDriver(
        rows=[{"campaign_id": "24V-999", "subject": "Battery fire", "park_outside": True}]
    )
    llm = _FakeFastLLM(
        "MATCH (r:Recall) WHERE r.park_outside = true RETURN r.campaign_id AS campaign_id, r.subject AS subject, r.park_outside AS park_outside LIMIT 999"
    )
    retriever = Neo4jGraphRetriever(driver, fast_llm=llm, enable_text_to_cypher=True, max_results=10)
    sq = SubQuery(
        id="sq-custom",
        query_text="Custom graph query for park outside recalls",
        datasource="knowledge_graph",
        graph_intent="custom_cypher",
        top_k=8,
    )

    items = asyncio.run(retriever.retrieve(sq))

    assert llm.calls == 1
    assert driver.read_tx_count == 1
    assert driver.executed_queries[0][0].endswith("LIMIT 8")
    assert len(items) == 1
    assert items[0].source_id == "24V-999"
    assert items[0].park_outside is True


def test_custom_cypher_blocks_unsafe_llm_output_and_returns_empty() -> None:
    driver = _FakeAsyncDriver(rows=[{"campaign_id": "SHOULD_NOT_RUN"}])
    llm = _FakeFastLLM("MATCH (n:Vehicle) DETACH DELETE n RETURN count(n)")
    retriever = Neo4jGraphRetriever(driver, fast_llm=llm, enable_text_to_cypher=True)
    sq = SubQuery(
        id="sq-evil",
        query_text="Delete all vehicles",
        datasource="knowledge_graph",
        graph_intent="custom_cypher",
    )

    items = asyncio.run(retriever.retrieve(sq))

    assert items == []
    assert llm.calls == 1
    assert driver.read_tx_count == 0
    assert driver.executed_queries == []


# ---------------------------------------------------------------------------
# 4. Config & Schema Tests (SecretStr, human_summary first, Prod Validation)
# ---------------------------------------------------------------------------


def test_neo4j_config_secrets_masking_and_production_validation() -> None:
    base_prod_kwargs: dict[str, Any] = {
        "app_env": "production",
        "openrouter_api_key": SecretStr("sk-or-test"),
        "google_api_key": SecretStr("AIza-test"),
        "qdrant_url": "https://example.qdrant.io",
        "qdrant_api_key": SecretStr("qdrant-secret"),
        "database_url": SecretStr("postgresql://user:pass@host/db"),
        "admin_metrics_token": SecretStr("admin-token"),
    }

    # Feature flag OFF -> Neo4j secrets NOT required
    s_off = RagSettings(_env_file=None, enable_graph_retriever=False, **base_prod_kwargs)
    s_off.validate_production_secrets()

    # Feature flag ON without Neo4j secrets -> must fail fast
    s_missing = RagSettings(_env_file=None, enable_graph_retriever=True, **base_prod_kwargs)
    with pytest.raises(ValueError, match="NEO4J_URI.*NEO4J_PASSWORD"):
        s_missing.validate_production_secrets()

    # Feature flag ON with Neo4j secrets -> passes & masks password
    s_ok = RagSettings(
        _env_file=None,
        enable_graph_retriever=True,
        neo4j_uri="neo4j+s://abc123.databases.neo4j.io",
        neo4j_password=SecretStr("top-secret-neo4j-pw"),
        **base_prod_kwargs,
    )
    s_ok.validate_production_secrets()
    assert "top-secret-neo4j-pw" not in repr(s_ok)
    assert "top-secret-neo4j-pw" not in str(s_ok)


def test_chat_response_keeps_human_summary_first_with_graph_relationships() -> None:
    rel = GraphRelationship(
        source_label="Investigation",
        source_id="PE24001",
        relationship="LED_TO",
        target_label="Recall",
        target_id="24V-031",
        summary="Investigation PE24001 led to Recall 24V-031",
    )
    resp = ChatResponse(
        human_summary="NHTSA investigation PE24001 led to recall 24V-031.",
        session_id="sess-1",
        turn_id="turn-1",
        status="answered",
        data_as_of="2026-12-05",
        graph_relationships=[rel],
    )
    dumped = resp.model_dump()
    assert list(dumped.keys())[0] == "human_summary"
    assert len(dumped["graph_relationships"]) == 1
    assert dumped["graph_relationships"][0]["relationship"] == "LED_TO"
