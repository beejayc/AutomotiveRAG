"""Async NHTSA 5-Star NCAP Crash Test Ratings client (api.nhtsa.gov/SafetyRatings).

Fetches official proactive crashworthiness ratings (Overall, Frontal, Side,
Side Pole, Rollover star ratings + crash-avoidance technologies) per
``vehicle_key`` with an in-memory TTL cache and fail-closed timeout behavior so
upstream API hiccups never block side-by-side vehicle comparisons.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from urllib.parse import quote

import httpx

from rag.schemas import NcapSafetyRating

logger = logging.getLogger(__name__)

NHTSA_NCAP_BASE_URL = "https://api.nhtsa.gov/SafetyRatings"
NHTSA_VEHICLE_PAGE_BASE = "https://www.nhtsa.gov/vehicle"


def parse_star_rating(raw: Any) -> int | None:
    """Parse a NHTSA star rating string (``'1'``..``'5'``) or return ``None``."""
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text or text.lower() == "not rated":
        return None
    try:
        val = int(float(text))
    except (TypeError, ValueError):
        return None
    return val if 1 <= val <= 5 else None


def _parse_rollover_pct(raw: Any) -> float | None:
    """Convert NHTSA ``RolloverPossibility`` (e.g. ``0.095``) to percentage (``9.5``)."""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if val <= 0.0:
        return None
    pct = val * 100.0 if val <= 1.0 else val
    return round(min(100.0, pct), 1)


def _clean_str(raw: Any) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    return "" if text.lower() in {"not rated", "none", "n/a"} else text


def _build_nhtsa_vehicle_url(year: int, make: str, model: str) -> str:
    return (
        f"{NHTSA_VEHICLE_PAGE_BASE}/{year}/"
        f"{quote(make.strip().upper(), safe='')}/"
        f"{quote(model.strip().upper(), safe='')}"
    )


def _rating_completeness_rank(rating: NcapSafetyRating) -> tuple[int, int, int]:
    """Rank variants so we pick the most informative rated trim."""
    has_overall = 1 if rating.overall_rating is not None else 0
    sub_count = sum(
        1
        for x in (
            rating.front_crash_rating,
            rating.side_crash_rating,
            rating.rollover_rating,
            rating.side_pole_crash_rating,
        )
        if x is not None
    )
    overall_val = rating.overall_rating or 0
    return (has_overall, sub_count, overall_val)


class NhtsaNcapClient:
    """Async client for ``https://api.nhtsa.gov/SafetyRatings`` with TTL cache."""

    def __init__(
        self,
        *,
        base_url: str = NHTSA_NCAP_BASE_URL,
        timeout_seconds: float = 5.0,
        cache_ttl_seconds: float = 86_400.0,
        max_variants: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._max_variants = max(1, max_variants)
        self._transport = transport
        # Cache maps vehicle_key -> (expires_at_monotonic, NcapSafetyRating | None)
        self._cache: dict[str, tuple[float, NcapSafetyRating | None]] = {}

    def _get_cached(self, vehicle_key: str) -> tuple[bool, NcapSafetyRating | None]:
        entry = self._cache.get(vehicle_key)
        if entry is None:
            return False, None
        expires_at, value = entry
        if time.monotonic() > expires_at:
            self._cache.pop(vehicle_key, None)
            return False, None
        return True, value

    def _set_cached(self, vehicle_key: str, value: NcapSafetyRating | None) -> None:
        self._cache[vehicle_key] = (time.monotonic() + self._cache_ttl_seconds, value)

    async def _fetch_variant_detail(
        self,
        client: httpx.AsyncClient,
        vehicle_id: int,
        *,
        year: int,
        make: str,
        model: str,
        variants_total: int,
    ) -> NcapSafetyRating | None:
        url = f"{self._base_url}/VehicleId/{vehicle_id}?format=json"
        resp = await client.get(url)
        resp.raise_for_status()
        payload = resp.json()
        results = payload.get("Results") or []
        if not results:
            return None
        row = results[0]
        return NcapSafetyRating(
            vehicle_id=int(row.get("VehicleId") or vehicle_id),
            vehicle_description=str(row.get("VehicleDescription") or "").strip(),
            overall_rating=parse_star_rating(row.get("OverallRating")),
            front_crash_rating=parse_star_rating(row.get("OverallFrontCrashRating")),
            front_crash_driver_rating=parse_star_rating(
                row.get("FrontCrashDriversideRating")
            ),
            front_crash_passenger_rating=parse_star_rating(
                row.get("FrontCrashPassengersideRating")
            ),
            side_crash_rating=parse_star_rating(row.get("OverallSideCrashRating")),
            side_crash_driver_rating=parse_star_rating(
                row.get("SideCrashDriversideRating")
            ),
            side_crash_passenger_rating=parse_star_rating(
                row.get("SideCrashPassengersideRating")
            ),
            side_pole_crash_rating=parse_star_rating(row.get("SidePoleCrashRating")),
            rollover_rating=parse_star_rating(row.get("RolloverRating")),
            rollover_possibility_pct=_parse_rollover_pct(row.get("RolloverPossibility")),
            dynamic_tip_result=_clean_str(row.get("dynamicTipResult")),
            electronic_stability_control=_clean_str(
                row.get("NHTSAElectronicStabilityControl")
            ),
            forward_collision_warning=_clean_str(
                row.get("NHTSAForwardCollisionWarning")
            ),
            lane_departure_warning=_clean_str(row.get("NHTSALaneDepartureWarning")),
            variants_evaluated=max(1, variants_total),
            nhtsa_url=_build_nhtsa_vehicle_url(year, make, model),
        )

    async def get_rating(
        self, *, year: int, make: str, model: str
    ) -> NcapSafetyRating | None:
        """Fetch NHTSA 5-Star NCAP crash ratings for a vehicle, failing closed to ``None``."""
        norm_make = make.strip().upper()
        norm_model = model.strip().upper()
        vkey = f"{norm_make}|{norm_model}|{year}"

        hit, cached_val = self._get_cached(vkey)
        if hit:
            return cached_val

        list_url = (
            f"{self._base_url}/modelyear/{year}"
            f"/make/{quote(norm_make, safe='')}"
            f"/model/{quote(norm_model, safe='')}?format=json"
        )

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                list_resp = await client.get(list_url)
                list_resp.raise_for_status()
                list_payload = list_resp.json()
                variants = list_payload.get("Results") or []
                vehicle_ids = [
                    int(v["VehicleId"])
                    for v in variants
                    if isinstance(v, dict) and v.get("VehicleId")
                ]
                if not vehicle_ids:
                    self._set_cached(vkey, None)
                    return None

                detail_tasks = [
                    self._fetch_variant_detail(
                        client,
                        vid,
                        year=year,
                        make=norm_make,
                        model=norm_model,
                        variants_total=len(vehicle_ids),
                    )
                    for vid in vehicle_ids[: self._max_variants]
                ]
                detail_results = await asyncio.gather(
                    *detail_tasks, return_exceptions=True
                )
                valid_ratings = [
                    r
                    for r in detail_results
                    if isinstance(r, NcapSafetyRating)
                    and (
                        r.overall_rating is not None
                        or r.front_crash_rating is not None
                        or r.side_crash_rating is not None
                        or r.rollover_rating is not None
                    )
                ]
                if not valid_ratings:
                    self._set_cached(vkey, None)
                    return None

                best = max(valid_ratings, key=_rating_completeness_rank)
                self._set_cached(vkey, best)
                return best
        except Exception as exc:
            logger.warning(
                "NHTSA NCAP SafetyRatings lookup failed closed for %s: %s", vkey, exc
            )
            return None
