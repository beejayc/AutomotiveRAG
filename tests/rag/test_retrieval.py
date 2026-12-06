"""Sprint 2 unit tests: QdrantHybridRetriever, VPICVinRetriever, and RetrieverRegistry.

All tests run 100% offline with mocked QdrantClient, QueryEmbedder, and httpx transport.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from qdrant_client import models

from rag.retrieval import (
    QdrantHybridRetriever,
    RetrieverAdapter,
    RetrieverRegistry,
    VPICVinRetriever,
    build_qdrant_filter,
    extract_vin,
    is_valid_vin,
)
from rag.schemas import SubQuery


class _MockQueryEmbedder:
    def embed_dense(self, text: str) -> list[float]:
        return [0.1, 0.2, 0.3]

    def embed_sparse(self, text: str) -> models.SparseVector:
        return models.SparseVector(indices=[1, 42], values=[0.9, 0.5])


# ---------------------------------------------------------------------------
# 1. Qdrant Payload Filter Builder tests
# ---------------------------------------------------------------------------


def test_build_qdrant_filter_empty_returns_none() -> None:
    sq = SubQuery(id="sq-empty", query_text="general brake failure")
    assert build_qdrant_filter(sq) is None


def test_build_qdrant_filter_single_and_multi_conditions() -> None:
    sq_single = SubQuery(
        id="sq-1",
        query_text="F-150 recalls",
        doc_types=["recall"],
    )
    f_single = build_qdrant_filter(sq_single)
    assert f_single is not None
    assert f_single.must is not None
    assert len(f_single.must) == 1
    assert f_single.must[0].key == "doc_type"
    assert f_single.must[0].match == models.MatchAny(any=["recall"])

    sq_multi = SubQuery(
        id="sq-2",
        query_text="2022 Hyundai Santa Fe P0301 recall 23V651000",
        doc_types=["recall", "tsb"],
        vehicle_keys=["HYUNDAI|SANTA FE|2022"],
        makes=["hyundai"],
        models=["santa fe"],
        years=[2022],
        dtc_codes=["p0301"],
        campaign_ids=["23v651000"],
    )
    f_multi = build_qdrant_filter(sq_multi)
    assert f_multi is not None
    assert f_multi.must is not None
    by_key = {cond.key: cond.match for cond in f_multi.must}
    assert set(by_key.keys()) == {
        "doc_type",
        "vehicle_keys",
        "makes",
        "models",
        "years",
        "dtc_codes",
        "campaign_ids",
    }
    assert by_key["doc_type"] == models.MatchAny(any=["recall", "tsb"])
    assert by_key["makes"] == models.MatchAny(any=["HYUNDAI"])
    assert by_key["models"] == models.MatchAny(any=["SANTA FE"])
    assert by_key["years"] == models.MatchAny(any=[2022])
    assert by_key["dtc_codes"] == models.MatchAny(any=["P0301"])
    assert by_key["campaign_ids"] == models.MatchAny(any=["23V651000"])


# ---------------------------------------------------------------------------
# 2. QdrantHybridRetriever tests
# ---------------------------------------------------------------------------


def test_qdrant_hybrid_retriever_rrf_prefetch_and_urgent_flags() -> None:
    mock_client = MagicMock()
    mock_point = SimpleNamespace(
        id="pt-recall-1",
        score=0.94,
        payload={
            "doc_type": "recall",
            "source_authority": "official_safety",
            "source_id": "23V651000",
            "parent_id": "23V651000",
            "vehicle_keys": ["FORD|F-150|2022"],
            "campaign_ids": ["23V651000"],
            "dtc_codes": [],
            "do_not_drive": True,
            "park_outside": True,
            "crash_flag": False,
            "fire_flag": True,
            "event_date": 20230922,
            "source_url": "https://www.nhtsa.gov/recalls?nhtsaId=23V651000",
            "text": "PARK OUTSIDE & DO NOT DRIVE: Brake fluid leak may cause fire.",
        },
    )
    mock_client.query_points.return_value = SimpleNamespace(points=[mock_point])

    retriever = QdrantHybridRetriever(
        client=mock_client,
        embedder=_MockQueryEmbedder(),
    )
    assert isinstance(retriever, RetrieverAdapter)
    assert retriever.datasource_name == "qdrant_hybrid"

    sq = SubQuery(
        id="sq-recall",
        query_text="2022 Ford F-150 park outside recall",
        doc_types=["recall"],
        vehicle_keys=["FORD|F-150|2022"],
        top_k=5,
    )
    items = asyncio.run(retriever.retrieve(sq))

    # Verify RRF prefetch call structure
    mock_client.query_points.assert_called_once()
    call_kwargs = mock_client.query_points.call_args.kwargs
    assert call_kwargs["collection_name"] == "automotive_safety_v1"
    assert call_kwargs["limit"] == 5
    assert call_kwargs["with_payload"] is True
    assert call_kwargs["query"] == models.FusionQuery(fusion=models.Fusion.RRF)
    assert len(call_kwargs["prefetch"]) == 2
    assert call_kwargs["prefetch"][0].using == "dense"
    assert call_kwargs["prefetch"][1].using == "sparse"
    assert call_kwargs["query_filter"] is not None

    # Verify EvidenceItem mapping & urgent flags preserved
    assert len(items) == 1
    ev = items[0]
    assert ev.point_id == "pt-recall-1"
    assert ev.doc_type == "recall"
    assert ev.source_authority == "official_safety"
    assert ev.source_id == "23V651000"
    assert ev.do_not_drive is True
    assert ev.park_outside is True
    assert ev.fire_flag is True
    assert ev.retrieval_score == pytest.approx(0.94)
    assert ev.sub_query_id == "sq-recall"


# ---------------------------------------------------------------------------
# 3. VPICVinRetriever tests
# ---------------------------------------------------------------------------


def test_vin_validation_and_extraction_helpers() -> None:
    assert is_valid_vin("1FTEW1EP5NFA12345") is True
    assert is_valid_vin("1ftew1ep5nfa12345") is True
    assert is_valid_vin("1FTEW1EP5NFA1234") is False  # 16 chars
    assert is_valid_vin("1FTEW1EP5NFI12345") is False  # contains 'I'
    assert is_valid_vin("1FTEW1EP5NFO12345") is False  # contains 'O'
    assert is_valid_vin("1FTEW1EP5NFQ12345") is False  # contains 'Q'

    assert extract_vin("Check recalls for VIN 1FTEW1EP5NFA12345 please") == "1FTEW1EP5NFA12345"
    assert extract_vin("No VIN in this query") is None


def test_vpic_vin_retriever_valid_in_scope() -> None:
    vin = "1FTEW1EP5NFA12345"

    def _handler(request: httpx.Request) -> httpx.Response:
        assert vin in str(request.url)
        return httpx.Response(
            200,
            json={
                "Results": [
                    {
                        "ErrorCode": "0",
                        "Make": "FORD MOTOR COMPANY",
                        "Model": "F-150",
                        "Series": "",
                        "ModelYear": "2022",
                        "Trim": "XLT",
                    }
                ]
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            retriever = VPICVinRetriever(http_client=client)
            assert isinstance(retriever, RetrieverAdapter)

            res = await retriever.decode_vin(vin)
            assert res.valid_format is True
            assert res.decoded is True
            assert res.make == "FORD"
            assert res.model == "F-150"
            assert res.year == 2022
            assert res.vehicle_key == "FORD|F-150|2022"
            assert res.in_poc_scope is True

            sq = SubQuery(id="sq-vin", query_text=f"Decode {vin}", datasource="vpic_vin")
            items = await retriever.retrieve(sq)
            assert len(items) == 1
            assert items[0].vehicle_keys == ["FORD|F-150|2022"]
            assert vin not in items[0].text  # Raw 17-char VIN never echoed into text

    asyncio.run(_run())


def test_vpic_vin_retriever_valid_out_of_scope() -> None:
    vin = "5UXKR0C55F0K12345"

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "Results": [
                    {
                        "ErrorCode": "0",
                        "Make": "BMW",
                        "Model": "X5",
                        "Series": "",
                        "ModelYear": "2015",
                    }
                ]
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            retriever = VPICVinRetriever(http_client=client)
            res = await retriever.decode_vin(vin)
            assert res.decoded is True
            assert res.make == "BMW"
            assert res.year == 2015
            assert res.vehicle_key == "BMW|X5|2015"
            assert res.in_poc_scope is False

    asyncio.run(_run())


def test_vpic_vin_retriever_invalid_vin_and_timeout_fallback() -> None:
    called = False

    def _timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise httpx.ReadTimeout("vPIC timed out")

    async def _run() -> None:
        nonlocal called
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(_timeout_handler)
        ) as client:
            retriever = VPICVinRetriever(http_client=client)

            # Invalid VIN should fail locally without touching HTTP
            bad = await retriever.decode_vin("BAD-VIN-123")
            assert bad.valid_format is False
            assert bad.decoded is False
            assert called is False

            # Valid VIN experiencing HTTP timeout falls back cleanly
            timed_out = await retriever.decode_vin("1FTEW1EP5NFA12345")
            assert called is True
            assert timed_out.valid_format is True
            assert timed_out.decoded is False
            assert timed_out.error is not None
            assert "timed out" in timed_out.error.lower()

            sq = SubQuery(
                id="sq-vin-timeout",
                query_text="1FTEW1EP5NFA12345",
                datasource="vpic_vin",
            )
            assert await retriever.retrieve(sq) == []

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 4. RetrieverRegistry tests
# ---------------------------------------------------------------------------


def test_retriever_registry_register_lookup_and_missing_error() -> None:
    registry = RetrieverRegistry()
    assert registry.available_datasources() == []

    qdrant = QdrantHybridRetriever(client=MagicMock(), embedder=_MockQueryEmbedder())
    vpic = VPICVinRetriever()

    registry.register(qdrant)
    registry.register(vpic)

    assert registry.available_datasources() == ["qdrant_hybrid", "vpic_vin"]
    assert registry.has("qdrant_hybrid") is True
    assert registry.has("knowledge_graph") is False
    assert registry.get("qdrant_hybrid") is qdrant
    assert registry.get("vpic_vin") is vpic

    with pytest.raises(KeyError, match="knowledge_graph"):
        registry.get("knowledge_graph")
