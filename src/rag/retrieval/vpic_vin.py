"""Runtime NHTSA vPIC VIN Decoder retriever adapter."""

from __future__ import annotations

import re
from typing import Any

import httpx
from pydantic import BaseModel

from ingestion.canonicalizer import canonicalize_vpic_record
from rag.config import MODEL_YEAR_MAX, MODEL_YEAR_MIN, TARGET_OEMS
from rag.schemas import EvidenceItem, SubQuery

VPIC_DECODE_URL_TEMPLATE = (
    "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}?format=json"
)
VIN_EXACT_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
VIN_SEARCH_RE = re.compile(r"\b([A-HJ-NPR-Z0-9]{17})\b")


def is_valid_vin(vin: str | None) -> bool:
    """Return True if ``vin`` is a syntactically valid 17-character VIN."""
    if not vin:
        return False
    return bool(VIN_EXACT_RE.match(vin.strip().upper()))


def extract_vin(text: str | None) -> str | None:
    """Extract the first 17-character VIN from free text, or return ``None``."""
    if not text:
        return None
    match = VIN_SEARCH_RE.search(text.upper())
    return match.group(1) if match else None


class VinDecodeResult(BaseModel):
    """Structured result of a runtime NHTSA vPIC VIN decode."""

    vin: str
    valid_format: bool
    decoded: bool
    vehicle_key: str | None = None
    make: str | None = None
    model: str | None = None
    year: int | None = None
    in_poc_scope: bool = False
    series: str | None = None
    trim: str | None = None
    error: str | None = None


class VPICVinRetriever:
    """Runtime NHTSA vPIC VIN decoder implementing :class:`RetrieverAdapter`."""

    datasource_name: str = "vpic_vin"

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 5.0,
    ) -> None:
        self._http_client = http_client
        self.timeout = timeout

    async def _fetch_vpic_json(self, vin: str) -> dict[str, Any]:
        url = VPIC_DECODE_URL_TEMPLATE.format(vin=vin)
        if self._http_client is not None:
            response = await self._http_client.get(url, timeout=self.timeout)
            response.raise_for_status()
            return response.json()

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json()

    async def decode_vin(self, raw_vin: str) -> VinDecodeResult:
        """Validate, decode via NHTSA vPIC, canonicalize, and check Phase 1 PoC scope."""
        vin = raw_vin.strip().upper()
        if not is_valid_vin(vin):
            return VinDecodeResult(
                vin=vin,
                valid_format=False,
                decoded=False,
                in_poc_scope=False,
                error="Invalid 17-character VIN format (letters I, O, Q are not permitted).",
            )

        try:
            payload = await self._fetch_vpic_json(vin)
        except httpx.TimeoutException:
            return VinDecodeResult(
                vin=vin,
                valid_format=True,
                decoded=False,
                in_poc_scope=False,
                error="NHTSA vPIC VIN lookup timed out.",
            )
        except httpx.HTTPError as exc:
            return VinDecodeResult(
                vin=vin,
                valid_format=True,
                decoded=False,
                in_poc_scope=False,
                error=f"NHTSA vPIC HTTP error: {exc}",
            )
        except Exception as exc:
            return VinDecodeResult(
                vin=vin,
                valid_format=True,
                decoded=False,
                in_poc_scope=False,
                error=f"Failed to parse NHTSA vPIC response: {exc}",
            )

        results = payload.get("Results")
        if not isinstance(results, list) or not results:
            return VinDecodeResult(
                vin=vin,
                valid_format=True,
                decoded=False,
                in_poc_scope=False,
                error="NHTSA vPIC returned no vehicle results for this VIN.",
            )

        row = results[0]
        canonical = canonicalize_vpic_record(row)
        if canonical is None:
            return VinDecodeResult(
                vin=vin,
                valid_format=True,
                decoded=False,
                in_poc_scope=False,
                error=row.get("ErrorText")
                or "NHTSA vPIC could not decode Make/Model/Year for this VIN.",
            )

        in_scope = (
            canonical.make in TARGET_OEMS
            and MODEL_YEAR_MIN <= canonical.year <= MODEL_YEAR_MAX
        )
        return VinDecodeResult(
            vin=vin,
            valid_format=True,
            decoded=True,
            vehicle_key=canonical.vehicle_key,
            make=canonical.make,
            model=canonical.model,
            year=canonical.year,
            in_poc_scope=in_scope,
            series=(row.get("Series") or "").strip() or None,
            trim=(row.get("Trim") or "").strip() or None,
        )

    async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]:
        """Decode a VIN from ``sub_query.query_text`` and return an ``EvidenceItem`` summary."""
        vin = extract_vin(sub_query.query_text)
        if not vin:
            return []

        result = await self.decode_vin(vin)
        if not result.decoded or not result.vehicle_key:
            return []

        scope_note = (
            "In Phase 1 PoC scope (2018-2026 target automaker)."
            if result.in_poc_scope
            else (
                "Outside Phase 1 PoC scope (Phase 1 covers 2018-2026 Toyota, Honda, "
                "Ford, Chevrolet, Tesla, Hyundai, Kia, and Subaru)."
            )
        )
        # Never embed raw 17-char VIN in narrative text (PRD §6.5 PII protection).
        text = (
            f"NHTSA vPIC VIN Decode Result: {result.year} {result.make} {result.model} "
            f"(vehicle_key={result.vehicle_key}). {scope_note} "
            "Verify individual physical vehicle recall completion status at "
            "https://www.nhtsa.gov/recalls."
        )
        return [
            EvidenceItem(
                point_id=f"vpic:{result.vehicle_key}",
                doc_type="recall",
                source_authority="official_safety",
                source_id=f"VPIC:{result.vehicle_key}",
                vehicle_keys=[result.vehicle_key],
                source_url="https://www.nhtsa.gov/recalls",
                text=text,
                retrieval_score=1.0,
                sub_query_id=sub_query.id,
            )
        ]
