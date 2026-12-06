"""Sprint 0 tests: typed config, Pydantic schemas, AgentState, and secret hygiene."""

from __future__ import annotations

import json
import operator
from pathlib import Path
from typing import get_args, get_type_hints

import pytest
from pydantic import ValidationError

from rag.config import (
    COLLECTION_NAME,
    DOC_TYPE_AUTHORITY_MAP,
    MODEL_YEAR_MAX,
    MODEL_YEAR_MIN,
    TARGET_OEMS,
    RagSettings,
)
from rag.schemas import (
    AnswerBody,
    ChatRequest,
    ChatResponse,
    CitationClickRequest,
    CitationItem,
    EvidenceByAuthority,
    EvidenceItem,
    ExecutionTrace,
    FeedbackRequest,
    GuardrailReport,
    MetricsSummaryResponse,
    QueryPlan,
    SubQuery,
    TopVehicleStat,
    UrgentAdvisory,
    VehicleContext,
)
from rag.state import AgentState

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Config & SecretStr tests
# ---------------------------------------------------------------------------


def test_secret_str_masks_all_secrets_in_repr_and_str() -> None:
    sentinel_values = {
        "openrouter_api_key": "sk-or-v1-super-secret-openrouter",
        "google_api_key": "AIza-super-secret-google-key",
        "qdrant_api_key": "qdrant-super-secret-jwt",
        "database_url": "postgresql://user:super-secret-db-pass@host:5432/rag",
        "langfuse_secret_key": "sk-lf-super-secret-langfuse",
        "admin_metrics_token": "admin-super-secret-bearer-token",
    }
    settings = RagSettings(_env_file=None, **sentinel_values)

    rendered_repr = repr(settings)
    rendered_str = str(settings)

    for field_name, secret_val in sentinel_values.items():
        assert secret_val not in rendered_repr, f"{field_name} leaked in repr()"
        assert secret_val not in rendered_str, f"{field_name} leaked in str()"
        secret_obj = getattr(settings, field_name)
        assert secret_obj is not None
        assert secret_obj.get_secret_value() == secret_val


def test_settings_defaults_and_ingestion_constants() -> None:
    settings = RagSettings(_env_file=None)

    assert settings.openrouter_base_url == "https://openrouter.ai/api/v1"
    assert settings.openrouter_planner_model == "google/gemini-4-hydrogen"
    assert settings.openrouter_drafter_model == "google/gemini-3.8-flash"
    assert settings.openrouter_fast_model == "google/gemini-3.8-flash"
    assert settings.decision_model == "gemini-decision-1"
    assert settings.qdrant_collection == COLLECTION_NAME == "automotive_safety_v1"
    assert settings.enable_graph_retriever is False
    assert settings.expose_execution_trace is True

    assert MODEL_YEAR_MIN == 2018
    assert MODEL_YEAR_MAX == 2026
    assert len(TARGET_OEMS) == 8
    assert "TOYOTA" in TARGET_OEMS
    assert DOC_TYPE_AUTHORITY_MAP["recall"] == "official_safety"
    assert DOC_TYPE_AUTHORITY_MAP["complaint"] == "owner_report"


def test_validate_production_secrets_behavior() -> None:
    # Development mode does not fail fast on missing secrets
    dev_settings = RagSettings(_env_file=None, app_env="development")
    dev_settings.validate_production_secrets()

    # Production mode fails fast listing missing keys
    prod_missing = RagSettings(_env_file=None, app_env="production")
    with pytest.raises(ValueError) as exc_info:
        prod_missing.validate_production_secrets()
    msg = str(exc_info.value)
    for key in (
        "OPENROUTER_API_KEY",
        "GOOGLE_API_KEY",
        "QDRANT_URL",
        "QDRANT_API_KEY",
        "DATABASE_URL",
        "ADMIN_METRICS_TOKEN",
    ):
        assert key in msg

    # Production mode passes when all required secrets are populated
    prod_ok = RagSettings(
        _env_file=None,
        app_env="production",
        openrouter_api_key="sk-or-valid",
        google_api_key="AIza-valid",
        qdrant_url="https://example.qdrant.io",
        qdrant_api_key="qdrant-valid",
        database_url="postgresql://user:pass@localhost:5432/db",
        admin_metrics_token="token-valid",
    )
    prod_ok.validate_production_secrets()


# ---------------------------------------------------------------------------
# 2. Pydantic Schema tests
# ---------------------------------------------------------------------------


def test_chat_response_human_summary_is_first_key() -> None:
    resp = ChatResponse(
        human_summary="Your 2022 Ford F-150 has one open safety recall.",
        session_id="sess-123",
        turn_id="turn-1",
        status="answered",
        data_as_of="2026-12-05",
        urgent_advisories=[
            UrgentAdvisory(
                advisory_type="PARK_OUTSIDE",
                campaign_id="23V651000",
                summary="Risk of under-hood fire while parked.",
                remedy="Dealers will replace the brake fluid sensor.",
                vehicle_keys=["FORD|F-150|2022"],
            )
        ],
        vehicle_context=VehicleContext(
            vehicle_key="FORD|F-150|2022",
            make="FORD",
            model="F-150",
            year=2022,
            vin_decoded=False,
            in_poc_scope=True,
        ),
        answer=AnswerBody(
            detailed_markdown="### Official Safety Records\n- Recall 23V651000 [1]",
            disclaimers=["Verify your specific VIN at NHTSA.gov/recalls."],
        ),
        citations=[
            CitationItem(
                index=1,
                source_id="23V651000",
                doc_type="recall",
                source_authority="official_safety",
                title="Ford F-150 Brake Fluid Sensor Recall",
                source_url="https://www.nhtsa.gov/recalls",
            )
        ],
        guardrails=GuardrailReport(
            intent_label="safety_query",
            intent_confidence=0.98,
            pii_redactions_applied=0,
            urgent_banner_verified=True,
            diy_repair_blocked=False,
        ),
        follow_up_suggestions=["Are there any TSBs for this model?"],
        execution_trace=ExecutionTrace(
            route_taken=["load_state", "intent_understand", "query_planner"],
            datasources_queried=["qdrant_hybrid"],
            sub_query_count=1,
            grader_retries=0,
            models_used={"planner": "google/gemini-2.5-pro"},
            latency_ms=420.5,
        ),
    )

    dumped = resp.model_dump()
    assert list(dumped.keys())[0] == "human_summary"

    parsed_json = json.loads(resp.model_dump_json())
    assert list(parsed_json.keys())[0] == "human_summary"
    assert dumped["evidence_by_authority"]["owner_report"]["is_unverified"] is True


@pytest.mark.parametrize(
    ("doc_type", "source_authority"),
    [
        ("recall", "official_safety"),
        ("investigation", "official_safety"),
        ("tsb", "dealer_bulletin"),
        ("dtc", "diagnostic_ref"),
        ("complaint", "owner_report"),
    ],
)
def test_evidence_item_accepts_valid_doc_type_and_authority(
    doc_type: str, source_authority: str
) -> None:
    item = EvidenceItem(
        point_id="pt-1",
        doc_type=doc_type,  # type: ignore[arg-type]
        source_authority=source_authority,  # type: ignore[arg-type]
        source_id="SRC-1",
        text="Sample verified safety text.",
    )
    assert item.doc_type == doc_type
    assert item.source_authority == source_authority


def test_evidence_item_rejects_invalid_doc_type_and_authority() -> None:
    with pytest.raises(ValidationError):
        EvidenceItem(
            point_id="pt-bad-type",
            doc_type="blog_post",  # type: ignore[arg-type]
            source_authority="official_safety",
            source_id="SRC-2",
            text="Invalid doc_type.",
        )

    with pytest.raises(ValidationError):
        EvidenceItem(
            point_id="pt-bad-auth",
            doc_type="recall",
            source_authority="forum_rumor",  # type: ignore[arg-type]
            source_id="SRC-3",
            text="Invalid source_authority.",
        )

    with pytest.raises(ValidationError):
        EvidenceItem(
            point_id="pt-mismatch",
            doc_type="complaint",
            source_authority="official_safety",
            source_id="SRC-4",
            text="Complaint must not be labeled official_safety.",
        )


def test_remaining_schemas_validate_cleanly() -> None:
    req = ChatRequest(message="Check recalls for 2022 Hyundai Santa Fe")
    assert req.message.startswith("Check recalls")

    plan = QueryPlan(
        sub_queries=[
            SubQuery(
                id="sq-1",
                query_text="2022 Hyundai Santa Fe recalls",
                doc_types=["recall"],
                vehicle_keys=["HYUNDAI|SANTA FE|2022"],
            )
        ],
        reasoning="Single recall lookup.",
        resolved_vehicle_key="HYUNDAI|SANTA FE|2022",
    )
    assert len(plan.sub_queries) == 1

    fb = FeedbackRequest(turn_id="turn-1", helpful=True, comment="Clear summary")
    assert fb.helpful is True

    click = CitationClickRequest(turn_id="turn-1", source_id="23V651000")
    assert click.source_id == "23V651000"

    metrics = MetricsSummaryResponse(
        window_days=7,
        total_queries=100,
        unique_sessions=42,
        vin_lookup_rate=0.25,
        urgent_alerts_triggered=3,
        out_of_scope_abstention_rate=0.05,
        total_pii_redactions=12,
        citation_ctr=0.35,
        helpfulness_rate=0.91,
        avg_latency_ms=850.0,
        top_vehicles=[TopVehicleStat(make="FORD", model="F-150", year=2022, query_count=15)],
    )
    assert metrics.top_vehicles[0].make == "FORD"

    ev_tiers = EvidenceByAuthority()
    assert ev_tiers.owner_report.is_unverified is True


# ---------------------------------------------------------------------------
# 3. AgentState TypedDict tests
# ---------------------------------------------------------------------------


def test_agent_state_raw_context_uses_operator_add_reducer() -> None:
    hints = get_type_hints(AgentState, include_extras=True)
    assert "raw_context" in hints
    metadata = get_args(hints["raw_context"])[1:]
    assert operator.add in metadata

    required_keys = {
        "session_id",
        "turn_id",
        "user_query",
        "messages",
        "active_vehicle",
        "intent_label",
        "intent_confidence",
        "extracted_entities",
        "sub_queries",
        "raw_context",
        "graded_context",
        "urgent_advisories",
        "retry_count",
        "planner_feedback",
        "abstention_reason",
        "draft_human_summary",
        "draft_detailed_markdown",
        "follow_up_suggestions",
        "repair_count",
        "guardrail_issues",
        "pii_redactions_applied",
        "response_status",
        "final_response",
        "execution_trace",
    }
    assert required_keys.issubset(set(hints.keys()))


# ---------------------------------------------------------------------------
# 4. Repo Secret Hygiene tests (.gitignore, .dockerignore, .env.example)
# ---------------------------------------------------------------------------


def test_gitignore_and_dockerignore_block_env_files() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")

    for name, content in ((".gitignore", gitignore), (".dockerignore", dockerignore)):
        lines = [line.strip() for line in content.splitlines()]
        assert ".env" in lines, f"{name} must exclude .env"
        assert (
            ".env*" in lines or ".env.*" in lines
        ), f"{name} must exclude .env.* / .env* variants"
        assert "!.env.example" in lines, f"{name} must allow !.env.example"


def test_env_example_has_required_placeholders_and_no_live_secrets() -> None:
    env_example_path = REPO_ROOT / ".env.example"
    assert env_example_path.exists()
    content = env_example_path.read_text(encoding="utf-8")

    expected_keys = [
        "OPENROUTER_API_KEY=",
        "GOOGLE_API_KEY=",
        "QDRANT_URL=",
        "QDRANT_API_KEY=",
        "DATABASE_URL=",
        "LANGFUSE_PUBLIC_KEY=",
        "LANGFUSE_SECRET_KEY=",
        "LANGFUSE_HOST=",
        "ADMIN_METRICS_TOKEN=",
        "OPENROUTER_PLANNER_MODEL=",
        "OPENROUTER_DRAFTER_MODEL=",
        "OPENROUTER_FAST_MODEL=",
        "DECISION_MODEL=",
        "ENABLE_GRAPH_RETRIEVER=false",
        "EXPOSE_EXECUTION_TRACE=true",
    ]
    for key in expected_keys:
        assert key in content, f".env.example missing {key}"

    # Ensure secret keys have empty values in .env.example
    secret_prefixes = (
        "OPENROUTER_API_KEY=",
        "GOOGLE_API_KEY=",
        "QDRANT_API_KEY=",
        "DATABASE_URL=",
        "LANGFUSE_SECRET_KEY=",
        "ADMIN_METRICS_TOKEN=",
    )
    for line in content.splitlines():
        stripped = line.strip()
        for prefix in secret_prefixes:
            if stripped.startswith(prefix):
                assert stripped == prefix, f"Secret placeholder {prefix} must be empty"
