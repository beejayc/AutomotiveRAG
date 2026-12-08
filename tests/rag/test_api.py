"""Sprint 5 tests: FastAPI endpoints, SSE streaming, Bearer auth, Langfuse & metrics.

Runs 100% offline using ``httpx.AsyncClient`` + ``ASGITransport`` against an
injected ``AppContainer`` backed by ``MemorySaver``, ``InMemoryUsageRepo``,
local Microsoft Presidio, and deterministic scripted graph doubles.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver

from rag.api.dependencies import AppContainer
from rag.api.main import create_app
from rag.config import RagSettings
from rag.graph import DraftOutput, GraphDependencies, build_rag_graph
from rag.guardrails.pii_scrubber import PresidioPIIScrubber
from rag.guardrails.safety_validator import ResponseGuardrailPipeline
from rag.llm.protocols import (
    ChunkGrade,
    IntentResult,
    SafetyCheckResult,
    SufficiencyResult,
)
from rag.observability.langfuse_client import (
    build_langfuse_callback,
    record_langfuse_scores,
)
from rag.observability.usage_repo import InMemoryUsageRepo
from rag.retrieval.base import RetrieverRegistry
from rag.schemas import ChatResponse, EvidenceItem, MetricsSummaryResponse, QueryPlan, SubQuery

ADMIN_TOKEN = "test-admin-secret-token-123"


# ---------------------------------------------------------------------------
# Offline Test Doubles & Fixtures
# ---------------------------------------------------------------------------


class _FakeStructuredLLM:
    """Minimal async structured LLM double returning a fixed Pydantic payload."""

    def __init__(self, result_obj: Any) -> None:
        self._result_obj = result_obj

    def with_structured_output(self, _schema_cls: type[Any]) -> "_FakeStructuredLLM":
        return self

    async def ainvoke(self, _messages: list[Any]) -> Any:
        return self._result_obj


class _FakeDecisionEngine:
    """Deterministic decision engine implementing all three decision protocols."""

    async def classify_intent(
        self,
        user_query: str,
        *,
        conversation_history: list[dict[str, str]] | None = None,
        active_vehicle: dict[str, Any] | None = None,
    ) -> IntentResult:
        return IntentResult(intent_label="safety_query", confidence=0.97)

    async def grade_chunks(
        self,
        user_query: str,
        chunks: list[EvidenceItem],
    ) -> list[ChunkGrade]:
        return [
            ChunkGrade(point_id=c.point_id, score=3, confidence=0.95)
            for c in chunks
        ]

    async def check_sufficiency(
        self,
        user_query: str,
        graded_chunks: list[EvidenceItem],
    ) -> SufficiencyResult:
        return SufficiencyResult(is_sufficient=bool(graded_chunks), confidence=0.94)

    async def check_safety(
        self,
        user_query: str,
        draft_text: str,
    ) -> SafetyCheckResult:
        return SafetyCheckResult(is_safe=True, has_diy_repair=False, confidence=0.99)


class _FakeRetriever:
    """In-memory ``RetrieverAdapter`` returning a single urgent recall item."""

    datasource_name = "qdrant_hybrid"

    async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]:
        return [
            EvidenceItem(
                point_id="pt-recall-23v651",
                doc_type="recall",
                source_authority="official_safety",
                source_id="23V651000",
                vehicle_keys=["HYUNDAI|SANTA FE|2022"],
                campaign_ids=["23V651000"],
                park_outside=True,
                fire_flag=True,
                source_url="https://www.nhtsa.gov/recalls?nhtsaId=23V651000",
                text="Recall 23V651000: ABS module brake fluid leak may cause engine fire while parked.",
                retrieval_score=0.95,
            )
        ]


class _FakeLangfuseClient:
    """Records ``create_score`` calls for unit-test assertions."""

    def __init__(self) -> None:
        self.scores: list[dict[str, Any]] = []

    def create_score(self, **kwargs: Any) -> None:
        self.scores.append(kwargs)


class _FakeQdrantClient:
    """Minimal Qdrant client stub for ``/health`` probe testing."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy

    def get_collections(self) -> dict[str, Any]:
        if not self.healthy:
            raise RuntimeError("Qdrant unreachable")
        return {"collections": []}


@pytest.fixture
def anyio_backend() -> str:
    """Run all async tests on the asyncio backend via anyio."""
    return "asyncio"


@pytest.fixture(scope="module")
def presidio_scrubber() -> PresidioPIIScrubber:
    """Share one loaded Presidio engine across the module."""
    return PresidioPIIScrubber()


def _build_test_app(
    presidio_scrubber: PresidioPIIScrubber,
    *,
    qdrant_healthy: bool = True,
) -> tuple[Any, AppContainer, _FakeLangfuseClient]:
    """Construct a FastAPI app wired with offline test doubles."""
    settings = RagSettings(
        _env_file=None,
        decision_backend="mock",
        admin_metrics_token=ADMIN_TOKEN,
        expose_execution_trace=True,
    )
    decision = _FakeDecisionEngine()
    registry = RetrieverRegistry()
    registry.register(_FakeRetriever())

    planner_llm = _FakeStructuredLLM(
        QueryPlan(
            sub_queries=[
                SubQuery(
                    id="sq-1",
                    query_text="2022 Hyundai Santa Fe recalls",
                    doc_types=["recall"],
                    vehicle_keys=["HYUNDAI|SANTA FE|2022"],
                )
            ],
            resolved_vehicle_key="HYUNDAI|SANTA FE|2022",
        )
    )
    drafter_llm = _FakeStructuredLLM(
        DraftOutput(
            human_summary=(
                "Your 2022 Hyundai Santa Fe has open Recall 23V651000. "
                "Owner Jane Doe (jane.doe@example.com) should schedule a free dealer repair."
            ),
            detailed_markdown="### Official Safety Records\n- Recall 23V651000 [1].",
            follow_up_suggestions=["Is the recall repair free?"],
        )
    )
    fast_llm = _FakeStructuredLLM(DraftOutput(human_summary="Follow-up answer."))

    checkpointer = MemorySaver()
    graph = build_rag_graph(
        GraphDependencies(
            settings=settings,
            intent_classifier=decision,
            context_grader=decision,
            retriever_registry=registry,
            guardrail_pipeline=ResponseGuardrailPipeline(
                pii_scrubber=presidio_scrubber,
                safety_checker=decision,
            ),
            planner_llm=planner_llm,
            drafter_llm=drafter_llm,
            fast_llm=fast_llm,
        ),
        checkpointer=checkpointer,
    )

    fake_langfuse = _FakeLangfuseClient()
    container = AppContainer(
        settings=settings,
        graph=graph,
        checkpointer=checkpointer,
        usage_repo=InMemoryUsageRepo(),
        pii_scrubber=presidio_scrubber,
        qdrant_client=_FakeQdrantClient(healthy=qdrant_healthy),
        langfuse_client=fake_langfuse,
    )
    application = create_app(container=container)
    application.state.container = container
    return application, container, fake_langfuse


def _parse_sse_frames(body: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse raw SSE text into a list of ``(event_name, parsed_json_data)`` tuples."""
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in body.strip().split("\n\n"):
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        if event_name and data_line:
            frames.append((event_name, json.loads(data_line)))
    return frames


# ---------------------------------------------------------------------------
# 1. Health Endpoint & Langfuse Graceful No-Op
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_health_endpoint_ok_and_degraded(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify /health reports qdrant, postgres, and presidio accurately."""
    app_ok, _, _ = _build_test_app(presidio_scrubber, qdrant_healthy=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_ok), base_url="http://test"
    ) as client:
        res = await client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["checks"] == {
        "qdrant": "ok",
        "postgres": "ok",
        "presidio": "ok",
        "neo4j": "disabled",
    }

    app_deg, _, _ = _build_test_app(presidio_scrubber, qdrant_healthy=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_deg), base_url="http://test"
    ) as client:
        res_deg = await client.get("/health")
    assert res_deg.status_code == 200
    assert res_deg.json()["status"] == "degraded"
    assert res_deg.json()["checks"]["qdrant"] == "error"


def test_langfuse_graceful_noop_when_keys_unset() -> None:
    """Verify Langfuse helpers degrade cleanly to no-ops without credentials."""
    settings = RagSettings(_env_file=None, langfuse_public_key=None, langfuse_secret_key=None)
    assert build_langfuse_callback(settings, trace_id="turn-1") is None
    assert record_langfuse_scores("turn-1", helpful=True, settings=settings) == []


# ---------------------------------------------------------------------------
# 2. Synchronous /api/v1/chat + Session CRUD
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_chat_endpoint_and_session_lifecycle(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify POST /api/v1/chat, human_summary first, PII scrub, and session GET/DELETE."""
    app, _, fake_langfuse = _build_test_app(presidio_scrubber)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Session does not exist yet
        res_missing = await client.get("/api/v1/sessions/sess-api-1")
        assert res_missing.status_code == 404

        # Execute synchronous chat turn
        res_chat = await client.post(
            "/api/v1/chat",
            json={
                "message": "Any fire recalls on my 2022 Hyundai Santa Fe?",
                "session_id": "sess-api-1",
            },
        )
        assert res_chat.status_code == 200
        raw_json = res_chat.json()
        assert list(raw_json.keys())[0] == "human_summary"

        parsed = ChatResponse.model_validate(raw_json)
        assert parsed.session_id == "sess-api-1"
        assert parsed.status == "answered"
        assert "PARK OUTSIDE" in parsed.human_summary.upper()
        assert "Jane Doe" not in parsed.human_summary
        assert "jane.doe@example.com" not in parsed.human_summary
        assert len(fake_langfuse.scores) >= 4

        # Session GET now returns checkpointed messages and active_vehicle
        res_sess = await client.get("/api/v1/sessions/sess-api-1")
        assert res_sess.status_code == 200
        sess_body = res_sess.json()
        assert len(sess_body["messages"]) == 2
        assert sess_body["active_vehicle"]["vehicle_key"] == "HYUNDAI|SANTA FE|2022"

        # Session DELETE clears state -> subsequent GET returns 404
        res_del = await client.delete("/api/v1/sessions/sess-api-1")
        assert res_del.status_code == 200
        assert res_del.json()["deleted"] is True

        res_after = await client.get("/api/v1/sessions/sess-api-1")
        assert res_after.status_code == 404


# ---------------------------------------------------------------------------
# 3. SSE /api/v1/chat/stream Event Ordering & Post-Validator Final Payload
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_chat_stream_emits_status_nodes_before_validated_final(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify SSE emits status per node and final ONLY after response_validator."""
    app, _, _ = _build_test_app(presidio_scrubber)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.post(
            "/api/v1/chat/stream",
            json={
                "message": "Check 2022 Hyundai Santa Fe recalls",
                "session_id": "sess-sse-1",
            },
        )

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    frames = _parse_sse_frames(res.text)
    assert len(frames) >= 5

    # Every event before the last must be "status"; the last must be "final"
    event_names = [name for name, _ in frames]
    assert event_names[-1] == "final"
    assert all(name == "status" for name in event_names[:-1])

    status_nodes = [data["node"] for _, data in frames[:-1]]
    assert "query_planner" in status_nodes
    assert "response_validator" in status_nodes
    assert "persist_state" in status_nodes
    assert status_nodes.index("response_validator") < status_nodes.index("persist_state")

    final_payload = frames[-1][1]
    assert list(final_payload.keys())[0] == "human_summary"
    final_resp = ChatResponse.model_validate(final_payload)
    assert "Jane Doe" not in final_resp.human_summary
    assert "PARK OUTSIDE" in final_resp.human_summary.upper()


# ---------------------------------------------------------------------------
# 4. Admin Bearer Auth + Feedback + Citation Click + Metrics Aggregation
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_admin_metrics_auth_and_feedback_aggregation(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify 401 without/wrong token, 200 with valid Bearer token, and KPI rollups."""
    app, _, fake_langfuse = _build_test_app(presidio_scrubber)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 401 without Authorization header
        res_no_auth = await client.get("/api/v1/metrics/summary")
        assert res_no_auth.status_code == 401

        # 401 with invalid Bearer token
        res_bad_auth = await client.get(
            "/api/v1/metrics/summary",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert res_bad_auth.status_code == 401

        # Run a chat turn, then submit feedback + citation click
        chat_res = await client.post(
            "/api/v1/chat",
            json={
                "message": "Check 2022 Hyundai Santa Fe recalls",
                "session_id": "sess-metrics-1",
            },
        )
        assert chat_res.status_code == 200
        turn_id = chat_res.json()["turn_id"]

        fb_res = await client.post(
            "/api/v1/feedback",
            json={"turn_id": turn_id, "helpful": True, "comment": "Very clear"},
        )
        assert fb_res.status_code == 200
        assert fb_res.json()["found"] is True
        assert any(s["name"] == "user_helpful" and s["value"] == 1.0 for s in fake_langfuse.scores)

        click_res = await client.post(
            "/api/v1/metrics/citation-click",
            json={
                "turn_id": turn_id,
                "source_id": "23V651000",
                "source_url": "https://www.nhtsa.gov/recalls?nhtsaId=23V651000",
            },
        )
        assert click_res.status_code == 200
        assert click_res.json()["found"] is True

        # 200 with valid Bearer token and verified KPI rollups
        metrics_res = await client.get(
            "/api/v1/metrics/summary?days=7",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
        )
        assert metrics_res.status_code == 200
        summary = MetricsSummaryResponse.model_validate(metrics_res.json())
        assert summary.total_queries == 1
        assert summary.unique_sessions == 1
        assert summary.urgent_alerts_triggered == 1
        assert summary.total_pii_redactions > 0
        assert summary.citation_ctr == 1.0
        assert summary.helpfulness_rate == 1.0
        assert len(summary.top_vehicles) == 1
        assert summary.top_vehicles[0].make == "HYUNDAI"
        assert summary.top_vehicles[0].model == "SANTA FE"
        assert summary.top_vehicles[0].year == 2022


@pytest.mark.anyio
async def test_cors_allows_vercel_frontend_origin(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify CORS headers permit requests from Vercel frontend deployments."""
    app, _, _ = _build_test_app(presidio_scrubber)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.options(
            "/api/v1/chat",
            headers={
                "Origin": "https://autosafety-intelligence-preview.vercel.app",
                "Access-Control-Request-Method": "POST",
            },
        )
    assert res.status_code == 200
    assert (
        res.headers.get("access-control-allow-origin")
        == "https://autosafety-intelligence-preview.vercel.app"
    )


def test_langsmith_enabled_in_dev_and_disabled_in_prod(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify LangSmith is active only in development and disabled in production."""
    import os

    from rag.observability.langsmith_client import (
        configure_langsmith_env,
        record_langsmith_feedback,
        should_use_langsmith,
    )
    from rag.schemas import GuardrailReport

    for var in (
        "LANGSMITH_TRACING",
        "LANGCHAIN_TRACING_V2",
        "LANGSMITH_API_KEY",
        "LANGSMITH_ENDPOINT",
        "LANGSMITH_PROJECT",
    ):
        monkeypatch.delenv(var, raising=False)

    # Local development -> LangSmith enabled
    dev_settings = RagSettings(
        _env_file=None,
        app_env="development",
        langsmith_tracing=True,
        langsmith_api_key="lsv2_test_key",
        langsmith_project="autosafety-local-test",
    )
    assert should_use_langsmith(dev_settings) is True
    assert configure_langsmith_env(dev_settings) is True
    assert os.environ["LANGSMITH_TRACING"] == "true"
    assert os.environ["LANGSMITH_API_KEY"] == "lsv2_test_key"
    assert os.environ["LANGSMITH_PROJECT"] == "autosafety-local-test"

    # Production -> LangSmith explicitly disabled (Langfuse handles prod)
    prod_settings = RagSettings(
        _env_file=None,
        app_env="production",
        langsmith_tracing=True,
        langsmith_api_key="lsv2_test_key",
    )
    assert should_use_langsmith(prod_settings) is False
    assert configure_langsmith_env(prod_settings) is False
    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false"

    # Feedback recording works with client and no-ops without one
    class _FakeLangSmithClient:
        def __init__(self) -> None:
            self.feedback: list[dict[str, Any]] = []

        def create_feedback(self, **kwargs: Any) -> None:
            self.feedback.append(kwargs)

    fake_ls = _FakeLangSmithClient()
    emitted = record_langsmith_feedback(
        run_id="00000000-0000-0000-0000-000000000001",
        guardrails=GuardrailReport(pii_redactions_applied=2, urgent_banner_verified=True),
        helpful=True,
        urgent_triggered=True,
        comment="Helpful local trace",
        client=fake_ls,
    )
    assert len(emitted) == 5
    assert any(item["key"] == "user_helpful" and item["score"] == 1.0 for item in fake_ls.feedback)
    assert record_langsmith_feedback("00000000-0000-0000-0000-000000000001", helpful=True) == []


# ---------------------------------------------------------------------------
# 6. Sprint 11: /health Neo4j Probe & /api/v1/chat graph_relationships
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_health_neo4j_probe_and_chat_graph_relationships(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify /health reports neo4j ok/degraded when enabled and /chat returns graph_relationships."""
    from rag.schemas import GraphRelationship

    class _FakeNeo4jDriver:
        def __init__(self, healthy: bool = True) -> None:
            self._healthy = healthy

        async def verify_connectivity(self) -> None:
            if not self._healthy:
                raise RuntimeError("Neo4j unreachable")

    app_ok, _, _ = _build_test_app(presidio_scrubber, qdrant_healthy=True)
    app_ok.state.container.settings = app_ok.state.container.settings.model_copy(
        update={"enable_graph_retriever": True}
    )
    app_ok.state.container.neo4j_driver = _FakeNeo4jDriver(healthy=True)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_ok), base_url="http://test"
    ) as client:
        res_ok = await client.get("/health")
    assert res_ok.status_code == 200
    assert res_ok.json()["status"] == "ok"
    assert res_ok.json()["checks"]["neo4j"] == "ok"

    # Degraded Neo4j connectivity
    app_ok.state.container.neo4j_driver = _FakeNeo4jDriver(healthy=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_ok), base_url="http://test"
    ) as client:
        res_deg = await client.get("/health")
    assert res_deg.status_code == 200
    assert res_deg.json()["status"] == "degraded"
    assert res_deg.json()["checks"]["neo4j"] == "degraded"

    # Verify /api/v1/chat serializes graph_relationships from ChatResponse
    rel = GraphRelationship(
        source_label="Investigation",
        source_id="PE24001",
        relationship="LED_TO",
        target_label="Recall",
        target_id="23V651000",
        summary="Investigation PE24001 led to Recall 23V651000",
    )
    app_chat, _, _ = _build_test_app(presidio_scrubber, qdrant_healthy=True)
    # Inject a lightweight graph returning a validated response containing graph_relationships
    orig_graph = app_chat.state.container.graph

    class _GraphWithRelationships:
        async def ainvoke(self, graph_input: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
            state = await orig_graph.ainvoke(graph_input, config=config)
            final = dict(state["final_response"])
            final["graph_relationships"] = [rel.model_dump()]
            state["final_response"] = final
            return state

    app_chat.state.container.graph = _GraphWithRelationships()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_chat), base_url="http://test"
    ) as client:
        res_chat = await client.post(
            "/api/v1/chat",
            json={"message": "Check 2022 Hyundai Santa Fe recalls", "session_id": "sess-gr-1"},
        )
    assert res_chat.status_code == 200
    body = res_chat.json()
    assert len(body["graph_relationships"]) == 1
    assert body["graph_relationships"][0]["relationship"] == "LED_TO"


# ---------------------------------------------------------------------------
# 7. Sprint 12: GraphRAG Usage Telemetry & Pydantic <-> TypeScript Parity
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_metrics_summary_graph_query_rate_aggregation(
    presidio_scrubber: PresidioPIIScrubber,
) -> None:
    """Verify graph_used tracking and graph_query_rate rollup in /api/v1/metrics/summary."""
    from rag.observability.usage_repo import USAGE_EVENTS_SCHEMA_SQL

    # Confirm Postgres DDL includes idempotent ALTER TABLE migration for graph_used
    assert "graph_used BOOLEAN NOT NULL DEFAULT FALSE" in USAGE_EVENTS_SCHEMA_SQL
    assert (
        "ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS graph_used BOOLEAN NOT NULL DEFAULT FALSE"
        in USAGE_EVENTS_SCHEMA_SQL
    )

    app, _, _ = _build_test_app(presidio_scrubber)
    orig_graph = app.state.container.graph
    turn_counter = {"n": 0}

    class _AlternatingGraph:
        async def ainvoke(
            self, graph_input: dict[str, Any], config: dict[str, Any]
        ) -> dict[str, Any]:
            turn_counter["n"] += 1
            state = await orig_graph.ainvoke(graph_input, config=config)
            final = dict(state["final_response"])
            trace = dict(final.get("execution_trace") or {})
            if turn_counter["n"] == 1:
                trace["datasources_queried"] = ["qdrant_hybrid"]
            else:
                trace["datasources_queried"] = ["qdrant_hybrid", "knowledge_graph"]
            final["execution_trace"] = trace
            state["final_response"] = final
            return state

    app.state.container.graph = _AlternatingGraph()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r1 = await client.post(
            "/api/v1/chat",
            json={"message": "Check 2022 Hyundai Santa Fe recalls", "session_id": "sess-g1"},
        )
        assert r1.status_code == 200
        r2 = await client.post(
            "/api/v1/chat",
            json={"message": "Which sibling models share this powertrain?", "session_id": "sess-g2"},
        )
        assert r2.status_code == 200

        metrics_res = await client.get(
            "/api/v1/metrics/summary?days=7",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
        )
        assert metrics_res.status_code == 200
        summary = MetricsSummaryResponse.model_validate(metrics_res.json())
        assert summary.total_queries == 2
        assert summary.graph_query_rate == 0.5


def test_pydantic_typescript_graph_contract_parity() -> None:
    """Verify frontend/src/types/rag.ts mirrors Sprint 12 Pydantic GraphRAG fields."""
    from pathlib import Path

    from rag.schemas import GraphRelationship

    ts_path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "types" / "rag.ts"
    ts_src = ts_path.read_text(encoding="utf-8")

    # GraphRelationship interface fields match Pydantic model fields
    assert "export interface GraphRelationship" in ts_src
    for field_name in GraphRelationship.model_fields:
        assert f"{field_name}:" in ts_src, f"Missing GraphRelationship.{field_name} in rag.ts"

    # ChatResponse and MetricsSummaryResponse include Sprint 12 fields
    assert "graph_relationships: GraphRelationship[];" in ts_src
    assert "graph_query_rate: number;" in ts_src
    assert "graph_query_rate" in MetricsSummaryResponse.model_fields
    assert "graph_relationships" in ChatResponse.model_fields
