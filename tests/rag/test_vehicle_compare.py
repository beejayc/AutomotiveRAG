"""Unit & API tests for Side-by-Side Used-Car Safety Comparison & Report Export."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from langgraph.checkpoint.memory import MemorySaver

from rag.api.dependencies import AppContainer
from rag.api.main import create_app
from rag.config import RagSettings
from rag.guardrails.pii_scrubber import PresidioPIIScrubber
from rag.observability.usage_repo import InMemoryUsageRepo
from rag.retrieval.vehicle_compare import (
    VehicleSafetyComparer,
    compute_safety_score,
)
from rag.schemas import CompareVehicleInput, VehicleCompareResponse


# ---------------------------------------------------------------------------
# Fake Async Neo4j Driver Double
# ---------------------------------------------------------------------------


class _FakeNeo4jResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def data(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _FakeNeo4jTx:
    def __init__(self, fixture_data: dict[str, Any]) -> None:
        self._data = fixture_data

    async def run(self, cypher: str, **params: Any) -> _FakeNeo4jResult:
        vk = params.get("vehicle_key", "")
        if "toUpper(v.vehicle_key) CONTAINS" in cypher:
            return _FakeNeo4jResult(self._data.get("catalog", []))
        if "HAS_DEFECT_STATS" in cypher:
            return _FakeNeo4jResult(self._data.get("defects", {}).get(vk, []))
        if "TARGETS_COMPONENT" in cypher:
            return _FakeNeo4jResult(self._data.get("recalls", {}).get(vk, []))
        if "INVESTIGATES" in cypher and "SHARES_POWERTRAIN_WITH" not in cypher:
            return _FakeNeo4jResult(self._data.get("investigations", {}).get(vk, []))
        if "APPLIES_TO" in cypher:
            return _FakeNeo4jResult([{"tsb_count": self._data.get("tsbs", {}).get(vk, 0)}])
        if "SHARES_POWERTRAIN_WITH" in cypher:
            return _FakeNeo4jResult(self._data.get("powertrain", {}).get(vk, []))
        if "MATCH (v:Vehicle {vehicle_key:" in cypher:
            meta = self._data.get("meta", {}).get(vk)
            return _FakeNeo4jResult([meta] if meta else [])
        return _FakeNeo4jResult([])


class _FakeNeo4jSession:
    def __init__(self, fixture_data: dict[str, Any]) -> None:
        self._data = fixture_data

    async def __aenter__(self) -> "_FakeNeo4jSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def execute_read(self, tx_fn: Any) -> list[dict[str, Any]]:
        return await tx_fn(_FakeNeo4jTx(self._data))


class _FakeNeo4jDriver:
    def __init__(self, fixture_data: dict[str, Any]) -> None:
        self._data = fixture_data

    def session(self, database: str = "neo4j") -> _FakeNeo4jSession:
        return _FakeNeo4jSession(self._data)


def _sample_graph_data() -> dict[str, Any]:
    return {
        "catalog": [
            {
                "vehicle_key": "HONDA|CIVIC|2022",
                "make": "HONDA",
                "model": "CIVIC",
                "year": 2022,
                "fuel_types": ["Regular"],
                "is_ev_available": False,
            },
            {
                "vehicle_key": "TOYOTA|COROLLA|2022",
                "make": "TOYOTA",
                "model": "COROLLA",
                "year": 2022,
                "fuel_types": ["Regular", "Hybrid"],
                "is_ev_available": False,
            },
        ],
        "meta": {
            "HONDA|CIVIC|2022": {
                "vehicle_key": "HONDA|CIVIC|2022",
                "make": "HONDA",
                "model": "CIVIC",
                "year": 2022,
                "fuel_types": ["Regular"],
                "drive_types": ["FWD"],
                "vclasses": ["Midsize Cars"],
                "mpg_comb_min": 31,
                "mpg_comb_max": 36,
                "is_ev_available": False,
            },
            "TOYOTA|COROLLA|2022": {
                "vehicle_key": "TOYOTA|COROLLA|2022",
                "make": "TOYOTA",
                "model": "COROLLA",
                "year": 2022,
                "fuel_types": ["Regular", "Hybrid"],
                "drive_types": ["FWD"],
                "vclasses": ["Compact Cars"],
                "mpg_comb_min": 32,
                "mpg_comb_max": 52,
                "is_ev_available": False,
            },
        },
        "defects": {
            "HONDA|CIVIC|2022": [
                {
                    "component_id": "STEERING",
                    "component_name": "STEERING",
                    "l1_category": "STEERING",
                    "complaint_count": 210,
                    "crash_count": 4,
                    "fire_count": 0,
                    "injury_count": 2,
                    "death_count": 0,
                    "towed_count": 8,
                    "medical_attn_count": 1,
                    "avg_mileage_valid": 24500.0,
                    "latest_complaint_date": 20251015,
                },
            ],
            "TOYOTA|COROLLA|2022": [
                {
                    "component_id": "ELECTRICAL SYSTEM",
                    "component_name": "ELECTRICAL SYSTEM",
                    "l1_category": "ELECTRICAL",
                    "complaint_count": 32,
                    "crash_count": 0,
                    "fire_count": 0,
                    "injury_count": 0,
                    "death_count": 0,
                    "towed_count": 1,
                    "medical_attn_count": 0,
                    "avg_mileage_valid": 19000.0,
                    "latest_complaint_date": 20250801,
                },
            ],
        },
        "recalls": {
            "HONDA|CIVIC|2022": [
                {
                    "campaign_id": "24V744000",
                    "subject": "Sticky steering gearbox worm wheel",
                    "defect_summary": "Steering gearbox worm wheel may swell.",
                    "consequence": "Increased steering effort and crash risk.",
                    "remedy": "Dealers will replace worm gear spring and grease.",
                    "report_date": "2024-10-03",
                    "units_affected": 1693199,
                    "do_not_drive": False,
                    "park_outside": False,
                    "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=24V744000",
                    "components": ["STEERING"],
                },
                {
                    "campaign_id": "23V999000",
                    "subject": "Fuel pump impeller fire hazard",
                    "defect_summary": "Fuel leak near exhaust.",
                    "consequence": "Fire risk while parked.",
                    "remedy": "Replace fuel pump module.",
                    "report_date": "2023-12-18",
                    "units_affected": 120000,
                    "do_not_drive": False,
                    "park_outside": True,
                    "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=23V999000",
                    "components": ["FUEL SYSTEM"],
                },
            ],
            "TOYOTA|COROLLA|2022": [
                {
                    "campaign_id": "22V500000",
                    "subject": "Software update for stability control",
                    "defect_summary": "VSC may stay off after restart.",
                    "consequence": "Reduced stability control.",
                    "remedy": "Dealer software reflash.",
                    "report_date": "2022-07-01",
                    "units_affected": 45000,
                    "do_not_drive": False,
                    "park_outside": False,
                    "recall_link": "https://www.nhtsa.gov/recalls?nhtsaId=22V500000",
                    "components": ["ELECTRONIC STABILITY CONTROL"],
                },
            ],
        },
        "investigations": {
            "HONDA|CIVIC|2022": [
                {
                    "action_number": "EA23003",
                    "inv_type": "EA",
                    "status": "OPEN",
                    "open_date": "2023-11-06",
                    "close_date": None,
                    "subject": "Sticky steering sensation",
                }
            ],
            "TOYOTA|COROLLA|2022": [],
        },
        "tsbs": {
            "HONDA|CIVIC|2022": 48,
            "TOYOTA|COROLLA|2022": 22,
        },
        "powertrain": {
            "HONDA|CIVIC|2022": [
                {
                    "peer_vehicle_key": "HONDA|CR-V|2022",
                    "shared_signature": "ICE:4CYL:1.5L:TURBO",
                    "powertrain_kind": "ICE",
                    "peer_recall_count": 3,
                    "peer_urgent_count": 1,
                    "peer_investigation_count": 1,
                    "sample_campaigns": ["24V744000", "23V858000"],
                }
            ],
            "TOYOTA|COROLLA|2022": [
                {
                    "peer_vehicle_key": "TOYOTA|COROLLA CROSS|2022",
                    "shared_signature": "ICE:4CYL:2.0L:NA",
                    "powertrain_kind": "ICE",
                    "peer_recall_count": 1,
                    "peer_urgent_count": 0,
                    "peer_investigation_count": 0,
                    "sample_campaigns": ["22V500000"],
                }
            ],
        },
    }


# ---------------------------------------------------------------------------
# Service & Scoring Unit Tests
# ---------------------------------------------------------------------------


def test_compute_safety_score_tiers() -> None:
    clean_score, clean_tier = compute_safety_score(
        do_not_drive_count=0,
        park_outside_count=0,
        recall_count=0,
        open_investigation_count=0,
        closed_investigation_count=0,
        total_complaints=5,
        total_crashes=0,
        total_fires=0,
        total_deaths=0,
        peer_urgent_count=0,
        peer_recall_count=0,
    )
    assert clean_score == 100
    assert clean_tier == "Low"

    high_risk_score, high_risk_tier = compute_safety_score(
        do_not_drive_count=2,
        park_outside_count=1,
        recall_count=6,
        open_investigation_count=2,
        closed_investigation_count=1,
        total_complaints=400,
        total_crashes=10,
        total_fires=4,
        total_deaths=1,
        peer_urgent_count=2,
        peer_recall_count=5,
    )
    assert high_risk_score < 40
    assert high_risk_tier == "High"


def test_vehicle_safety_comparer_full_comparison_and_markdown() -> None:
    async def _run() -> None:
        driver = _FakeNeo4jDriver(_sample_graph_data())
        comparer = VehicleSafetyComparer(driver, data_as_of="2026-12-05")

        result = await comparer.compare_vehicles(
            [
                CompareVehicleInput(make="Honda", model="Civic", year=2022),
                CompareVehicleInput(make="Toyota", model="Corolla", year=2022),
            ]
        )

        assert isinstance(result, VehicleCompareResponse)
        assert len(result.vehicles) == 2
        civic, corolla = result.vehicles

        assert civic.vehicle_key == "HONDA|CIVIC|2022"
        assert civic.recall_count == 2
        assert civic.park_outside_count == 1
        assert civic.urgent_advisory_count == 1
        assert civic.open_investigation_count == 1
        assert civic.total_complaints == 210
        assert civic.tsb_count == 48
        assert civic.shared_powertrain_peer_count == 1
        assert civic.shared_powertrain_recall_count == 3

        assert corolla.vehicle_key == "TOYOTA|COROLLA|2022"
        assert corolla.recall_count == 1
        assert corolla.urgent_advisory_count == 0
        assert corolla.safety_score > civic.safety_score
        assert result.recommended_vehicle_key == "TOYOTA|COROLLA|2022"

        # Markdown report checks
        md = result.markdown_report
        assert "# Side by Side Car Safety Comparison: 2022 Honda Civic vs. 2022 Toyota Corolla" in md
        assert "Side-by-Side Safety Scorecard" in md
        assert "PARK OUTSIDE" in md
        assert "24V744000" in md
        assert "HONDA|CR-V|2022" in md
        assert "Unverified Owner Reports" in md

    asyncio.run(_run())


def test_vehicle_safety_comparer_handles_missing_vehicle() -> None:
    async def _run() -> None:
        driver = _FakeNeo4jDriver(_sample_graph_data())
        comparer = VehicleSafetyComparer(driver)

        result = await comparer.compare_vehicles(
            [
                CompareVehicleInput(make="Toyota", model="Corolla", year=2022),
                CompareVehicleInput(make="Honda", model="Nonexistent", year=2022),
            ]
        )

        assert result.vehicles[0].found_in_graph is True
        assert result.vehicles[1].found_in_graph is False
        assert result.recommended_vehicle_key == "TOYOTA|COROLLA|2022"
        assert "no records were found" in result.verdict_summary.lower()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# FastAPI Endpoint Tests
# ---------------------------------------------------------------------------


def _build_test_app(neo4j_driver: Any | None) -> Any:
    settings = RagSettings(
        app_env="development",
        decision_backend="mock",
        enable_graph_retriever=neo4j_driver is not None,
    )
    container = AppContainer(
        settings=settings,
        graph=None,  # type: ignore[arg-type]
        checkpointer=MemorySaver(),
        usage_repo=InMemoryUsageRepo(),
        pii_scrubber=PresidioPIIScrubber(),
        neo4j_driver=neo4j_driver,
    )
    application = create_app(container=container)
    application.state.container = container
    return application


def test_api_vehicles_and_compare_endpoints() -> None:
    async def _run() -> None:
        app = _build_test_app(_FakeNeo4jDriver(_sample_graph_data()))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            cat_resp = await client.get("/api/v1/vehicles")
            assert cat_resp.status_code == 200
            cat_body = cat_resp.json()
            assert cat_body["total"] == 2
            assert cat_body["vehicles"][0]["vehicle_key"] == "HONDA|CIVIC|2022"

            cmp_resp = await client.post(
                "/api/v1/compare",
                json={
                    "vehicles": [
                        {"make": "Honda", "model": "Civic", "year": 2022},
                        {"make": "Toyota", "model": "Corolla", "year": 2022},
                    ]
                },
            )
            assert cmp_resp.status_code == 200
            cmp_body = cmp_resp.json()
            assert cmp_body["recommended_vehicle_key"] == "TOYOTA|COROLLA|2022"
            assert len(cmp_body["vehicles"]) == 2
            assert "markdown_report" in cmp_body and len(cmp_body["markdown_report"]) > 100

    asyncio.run(_run())


def test_api_compare_returns_503_when_neo4j_unavailable() -> None:
    async def _run() -> None:
        app = _build_test_app(neo4j_driver=None)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/compare",
                json={
                    "vehicles": [
                        {"make": "Honda", "model": "Civic", "year": 2022},
                        {"make": "Toyota", "model": "Corolla", "year": 2022},
                    ]
                },
            )
            assert resp.status_code == 503
            assert "Neo4j" in resp.json()["detail"]

    asyncio.run(_run())


def test_api_compare_supports_single_vehicle_report() -> None:
    async def _run() -> None:
        app = _build_test_app(_FakeNeo4jDriver(_sample_graph_data()))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/compare",
                json={"vehicles": [{"make": "Honda", "model": "Civic", "year": 2022}]},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert len(body["vehicles"]) == 1
            assert body["vehicles"][0]["vehicle_key"] == "HONDA|CIVIC|2022"
            assert "# Car Safety Score Report: 2022 Honda Civic" in body["markdown_report"]
            assert body["highlights"] == []

    asyncio.run(_run())


def test_api_compare_rejects_empty_vehicle_list() -> None:
    async def _run() -> None:
        app = _build_test_app(_FakeNeo4jDriver(_sample_graph_data()))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/v1/compare", json={"vehicles": []})
            assert resp.status_code == 422

    asyncio.run(_run())
