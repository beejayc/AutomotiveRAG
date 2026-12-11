"""Offline tests for NHTSA 5-Star NCAP Crash Test Ratings client & comparison integration."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from rag.retrieval.nhtsa_ncap import NhtsaNcapClient, parse_star_rating
from rag.retrieval.vehicle_compare import VehicleSafetyComparer
from rag.schemas import CompareVehicleInput, NcapSafetyRating


def test_parse_star_rating_handles_valid_and_not_rated() -> None:
    assert parse_star_rating("5") == 5
    assert parse_star_rating(4) == 4
    assert parse_star_rating("Not Rated") is None
    assert parse_star_rating("") is None
    assert parse_star_rating(None) is None
    assert parse_star_rating(0) is None
    assert parse_star_rating(6) is None
    assert parse_star_rating(True) is None


def test_ncap_client_parses_ratings_and_caches_by_vehicle_key() -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        path = request.url.path
        if path.endswith("/modelyear/2022/make/HONDA/model/CIVIC"):
            return httpx.Response(
                200,
                json={
                    "Count": 2,
                    "Results": [
                        {"VehicleId": 16477, "VehicleDescription": "2022 Honda CIVIC 2 DR"},
                        {"VehicleId": 16478, "VehicleDescription": "2022 Honda CIVIC 4 DR FWD"},
                    ],
                },
            )
        if path.endswith("/VehicleId/16477"):
            return httpx.Response(
                200,
                json={
                    "Count": 1,
                    "Results": [
                        {
                            "VehicleId": 16477,
                            "VehicleDescription": "2022 Honda CIVIC 2 DR",
                            "OverallRating": "Not Rated",
                            "OverallFrontCrashRating": "Not Rated",
                            "OverallSideCrashRating": "Not Rated",
                            "RolloverRating": "Not Rated",
                        }
                    ],
                },
            )
        if path.endswith("/VehicleId/16478"):
            return httpx.Response(
                200,
                json={
                    "Count": 1,
                    "Results": [
                        {
                            "VehicleId": 16478,
                            "VehicleDescription": "2022 Honda CIVIC 4 DR FWD",
                            "OverallRating": "5",
                            "OverallFrontCrashRating": "4",
                            "FrontCrashDriversideRating": "5",
                            "FrontCrashPassengersideRating": "4",
                            "OverallSideCrashRating": "5",
                            "SideCrashDriversideRating": "5",
                            "SideCrashPassengersideRating": "5",
                            "SidePoleCrashRating": "5",
                            "RolloverRating": "5",
                            "RolloverPossibility": 0.095,
                            "dynamicTipResult": "No Tip",
                            "NHTSAElectronicStabilityControl": "Standard",
                            "NHTSAForwardCollisionWarning": "Standard",
                            "NHTSALaneDepartureWarning": "Standard",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    async def _run() -> None:
        client = NhtsaNcapClient(transport=httpx.MockTransport(handler))
        rating = await client.get_rating(year=2022, make="Honda", model="Civic")
        assert rating is not None
        assert rating.vehicle_id == 16478
        assert rating.overall_rating == 5
        assert rating.front_crash_rating == 4
        assert rating.side_crash_rating == 5
        assert rating.side_pole_crash_rating == 5
        assert rating.rollover_rating == 5
        assert rating.rollover_possibility_pct == 9.5
        assert rating.electronic_stability_control == "Standard"
        assert rating.forward_collision_warning == "Standard"
        assert rating.lane_departure_warning == "Standard"
        assert rating.variants_evaluated == 2
        assert rating.nhtsa_url == "https://www.nhtsa.gov/vehicle/2022/HONDA/CIVIC"

        calls_after_first = call_count
        # Second lookup should be served from TTL cache without HTTP calls
        cached = await client.get_rating(year=2022, make="HONDA", model="CIVIC")
        assert cached == rating
        assert call_count == calls_after_first

    asyncio.run(_run())


def test_ncap_client_fails_closed_on_network_error() -> None:
    def failing_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("simulated timeout")

    async def _run() -> None:
        client = NhtsaNcapClient(transport=httpx.MockTransport(failing_handler))
        rating = await client.get_rating(year=2022, make="Toyota", model="Corolla")
        assert rating is None

    asyncio.run(_run())


class _StubNcapClient:
    def __init__(self, ratings: dict[str, NcapSafetyRating | None]) -> None:
        self._ratings = ratings

    async def get_rating(
        self, *, year: int, make: str, model: str
    ) -> NcapSafetyRating | None:
        key = f"{make.strip().upper()}|{model.strip().upper()}|{year}"
        return self._ratings.get(key)


class _EmptyResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def data(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _MinimalNeo4jTx:
    async def run(self, cypher: str, **params: Any) -> _EmptyResult:
        vk = params.get("vehicle_key", "")
        if "MATCH (v:Vehicle {vehicle_key:" in cypher:
            make, model, year_str = vk.split("|")
            return _EmptyResult(
                [
                    {
                        "vehicle_key": vk,
                        "make": make,
                        "model": model,
                        "year": int(year_str),
                        "fuel_types": ["Regular"],
                        "drive_types": ["FWD"],
                        "vclasses": ["Compact Cars"],
                        "mpg_comb_min": 32,
                        "mpg_comb_max": 38,
                        "is_ev_available": False,
                    }
                ]
            )
        if "APPLIES_TO" in cypher:
            return _EmptyResult([{"tsb_count": 5}])
        return _EmptyResult([])


class _MinimalNeo4jSession:
    async def __aenter__(self) -> "_MinimalNeo4jSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def execute_read(self, tx_fn: Any) -> list[dict[str, Any]]:
        return await tx_fn(_MinimalNeo4jTx())


class _MinimalNeo4jDriver:
    def session(self, database: str = "neo4j") -> _MinimalNeo4jSession:
        return _MinimalNeo4jSession()


def test_vehicle_compare_includes_ncap_highlights_and_markdown() -> None:
    stub_ncap = _StubNcapClient(
        {
            "HONDA|CIVIC|2022": NcapSafetyRating(
                vehicle_id=16478,
                vehicle_description="2022 Honda CIVIC 4 DR FWD",
                overall_rating=5,
                front_crash_rating=4,
                side_crash_rating=5,
                rollover_rating=5,
                rollover_possibility_pct=9.5,
                electronic_stability_control="Standard",
                forward_collision_warning="Standard",
                lane_departure_warning="Standard",
                nhtsa_url="https://www.nhtsa.gov/vehicle/2022/HONDA/CIVIC",
            ),
            "TOYOTA|COROLLA|2022": NcapSafetyRating(
                vehicle_id=16499,
                vehicle_description="2022 Toyota COROLLA 4 DR FWD",
                overall_rating=4,
                front_crash_rating=4,
                side_crash_rating=5,
                rollover_rating=4,
                rollover_possibility_pct=10.8,
                nhtsa_url="https://www.nhtsa.gov/vehicle/2022/TOYOTA/COROLLA",
            ),
        }
    )

    async def _run() -> None:
        comparer = VehicleSafetyComparer(
            _MinimalNeo4jDriver(),
            ncap_client=stub_ncap,
        )
        result = await comparer.compare_vehicles(
            [
                CompareVehicleInput(make="Honda", model="Civic", year=2022),
                CompareVehicleInput(make="Toyota", model="Corolla", year=2022),
            ]
        )
        assert result.vehicles[0].ncap_rating is not None
        assert result.vehicles[0].ncap_rating.overall_rating == 5
        assert result.vehicles[1].ncap_rating is not None
        assert result.vehicles[1].ncap_rating.overall_rating == 4

        ncap_highlights = [
            h
            for h in result.highlights
            if h.category == "NHTSA 5-Star Crashworthiness (NCAP)"
        ]
        assert len(ncap_highlights) == 1
        assert ncap_highlights[0].winner_vehicle_key == "HONDA|CIVIC|2022"

        md = result.markdown_report
        assert "NHTSA 5-Star Overall (NCAP)" in md
        assert "Official NHTSA 5-Star Crashworthiness (NCAP)" in md
        assert "5/5 Stars" in md
        assert "9.5% rollover risk" in md

    asyncio.run(_run())
