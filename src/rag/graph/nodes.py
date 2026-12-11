"""Pure, dependency-injected LangGraph node functions for AutoSafety Intelligence.

This module implements the core 9-stage agentic RAG state machine described in
``System Design (RAG).md`` (§3 & §6). Every node is an explicit, stateless
function accepting ``(state, deps)`` so the graph can be tested deterministically
with mocked LLMs, decision engines, and retrievers, and swapped cleanly between
``MemorySaver`` (tests) and ``AsyncPostgresSaver`` (production).

Node Execution Overview:
    1. ``load_state_node``         — Initializes per-turn state & trace; keeps session memory.
    2. ``intent_understand_node``  — Extracts regex signals & classifies intent/jailbreak.
    3. ``safe_refusal_node``       — Deterministic refusal for jailbreaks / out-of-domain.
    4. ``direct_answer_node``      — Fast follow-up answer grounded in prior ``graded_context``.
    5. ``query_planner_node``      — Decomposes query into 1–4 canonicalized ``SubQuery`` items.
    6. ``retrieve_worker_node``    — Parallel ``Send()`` worker calling ``RetrieverRegistry``.
    7. ``merge_context_node``      — Deduplicates results & hoists ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE``.
    8. ``context_grader_node``     — Scores chunks (0..3), checks sufficiency, manages 3-retry loop.
    9. ``response_drafter_node``   — Synthesizes ``human_summary`` + 4-tier markdown (or abstains).
   10. ``response_validator_node`` — Runs Presidio PII scrubbing, urgent banner & DIY checks.
   11. ``persist_state_node``      — Assembles validated ``ChatResponse`` & updates windowed history.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any

from ingestion.canonicalizer import (
    build_vehicle_key,
    canonicalize_campaign_id,
    canonicalize_make,
    canonicalize_model,
)
from rag.config import MODEL_YEAR_MAX, MODEL_YEAR_MIN, TARGET_OEMS, RagSettings
from rag.graph.prompts import (
    DIRECT_ANSWER_SYSTEM_PROMPT,
    RESPONSE_DRAFTER_SYSTEM_PROMPT,
    DraftOutput,
    build_direct_answer_user_prompt,
    build_query_planner_system_prompt,
    build_query_planner_user_prompt,
    build_response_drafter_user_prompt,
)
from rag.guardrails.safety_validator import (
    ResponseGuardrailPipeline,
    verify_urgent_advisory_banner,
)
from rag.llm.openrouter_client import ainvoke_structured, resolve_openrouter_model
from rag.llm.protocols import ContextGrader, IntentClassifier
from rag.retrieval.base import RetrieverRegistry
from rag.schemas import (
    AnswerBody,
    ChatResponse,
    CitationItem,
    EvidenceByAuthority,
    EvidenceItem,
    ExecutionTrace,
    GraphRelationship,
    GuardrailReport,
    OwnerReportEvidence,
    QueryPlan,
    ResponseStatus,
    SubQuery,
    UrgentAdvisory,
    VehicleContext,
)
from rag.state import AgentState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Deterministic Regex Patterns & Constants
# ---------------------------------------------------------------------------

_VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
_DTC_RE = re.compile(r"\b[PBCU][0-9]{4}\b", re.IGNORECASE)
_CAMPAIGN_RE = re.compile(r"\b\d{2}[VECT]-?\d{3,6}\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")

STANDARD_SAFETY_DISCLAIMER: str = (
    "Safety information is sourced from NHTSA and manufacturer bulletins. "
    "Always verify open recalls for your specific 17-character VIN at "
    "https://www.nhtsa.gov/recalls and consult an authorized dealership or "
    "certified technician before performing any vehicle repair."
)

_UNVERIFIED_OWNER_REPORT_DISCLAIMER: str = (
    "Owner reports reflect unverified consumer complaints submitted to NHTSA "
    "and do not represent an official recall or safety defect determination."
)

_AUTHORITY_ORDER: tuple[str, ...] = (
    "official_safety",
    "dealer_bulletin",
    "diagnostic_ref",
    "owner_report",
)

_SAFE_DIY_FALLBACK_SUMMARY: str = (
    "For your safety, I cannot provide step-by-step mechanical repair instructions "
    "or disassembly procedures. Please contact an authorized dealership (recall "
    "remedies are performed free of charge) or a certified automotive technician "
    "to inspect and repair your vehicle."
)


# ---------------------------------------------------------------------------
# Dependency Injection Container
# ---------------------------------------------------------------------------


@dataclass
class GraphDependencies:
    """All external dependencies injected into the LangGraph state machine.

    Keeping dependencies in an explicit container ensures nodes remain pure,
    transparent, and trivially mockable in offline CI tests.

    Attributes:
        settings: Runtime ``RagSettings`` controlling model tiers, retry limits,
            and feature flags.
        intent_classifier: Pluggable ``IntentClassifier`` (``gemini-decision-1``
            or mock) used by ``intent_understand_node``.
        context_grader: Pluggable ``ContextGrader`` (``gemini-decision-1`` or
            mock) used by ``context_grader_node``.
        retriever_registry: ``RetrieverRegistry`` mapping datasource names
            (``qdrant_hybrid``, ``vpic_vin``, and Phase 2 ``knowledge_graph``)
            to ``RetrieverAdapter`` implementations.
        guardrail_pipeline: ``ResponseGuardrailPipeline`` combining Microsoft
            Presidio PII scrubbing, urgent banner checks, and DIY repair checks.
        planner_llm: Tiered OpenRouter client for ``query_planner_node``.
        drafter_llm: Tiered OpenRouter client for ``response_drafter_node``.
        fast_llm: Tiered OpenRouter client for ``direct_answer_node``.
        min_chunk_score: Minimum relevance rubric score (0..3) required for a
            retrieved chunk to pass ``context_grader_node`` (default ``2``).
        worker_timeout_seconds: Per-worker timeout for parallel retrieval calls.
        max_history_messages: Maximum number of chat messages kept in the
            windowed session history (default ``12`` = 6 turns).
    """

    settings: RagSettings
    intent_classifier: IntentClassifier
    context_grader: ContextGrader
    retriever_registry: RetrieverRegistry
    guardrail_pipeline: ResponseGuardrailPipeline
    planner_llm: Any
    drafter_llm: Any
    fast_llm: Any
    min_chunk_score: int = 2
    worker_timeout_seconds: float = 12.0
    max_history_messages: int = 12


# ---------------------------------------------------------------------------
# Pure Helper Functions (Entity Extraction, Canonicalization & Trace)
# ---------------------------------------------------------------------------


def extract_deterministic_entities(user_query: str) -> dict[str, Any]:
    """Extract deterministic automotive signals from ``user_query`` via regex.

    Detects 17-character VINs, OBD-II DTC fault codes, NHTSA recall campaign
    IDs, and 4-digit model years without incurring any LLM latency.

    Args:
        user_query: Raw user message string.

    Returns:
        Dictionary containing deduplicated lists under ``vins``, ``dtc_codes``,
        ``campaign_ids``, and ``years``.
    """
    vins = list(dict.fromkeys(_VIN_RE.findall(user_query.upper())))
    dtc_codes = list(dict.fromkeys(m.upper() for m in _DTC_RE.findall(user_query)))

    raw_campaigns = _CAMPAIGN_RE.findall(user_query)
    campaign_ids: list[str] = []
    for raw in raw_campaigns:
        canon = canonicalize_campaign_id(raw)
        value = canon.campaign_id if canon is not None else raw.upper().replace("-", "")
        if value not in campaign_ids:
            campaign_ids.append(value)

    years = list(dict.fromkeys(int(y) for y in _YEAR_RE.findall(user_query)))

    return {
        "vins": vins,
        "dtc_codes": dtc_codes,
        "campaign_ids": campaign_ids,
        "years": years,
    }


def _parse_vehicle_key(
    vehicle_key: str,
    *,
    vin_decoded: bool = False,
) -> dict[str, Any] | None:
    """Parse a canonical ``MAKE|MODEL|YEAR`` key into an ``active_vehicle`` dict.

    Args:
        vehicle_key: Canonical vehicle identifier (e.g., ``"FORD|F-150|2022"``).
        vin_decoded: Whether the vehicle was resolved via NHTSA vPIC VIN decode.

    Returns:
        Normalized vehicle context dictionary including ``in_poc_scope``, or
        ``None`` if ``vehicle_key`` does not have three valid segments.
    """
    parts = [p.strip() for p in vehicle_key.split("|")]
    if len(parts) != 3:
        return None
    make = canonicalize_make(parts[0])
    model = canonicalize_model(parts[1], make=make)
    try:
        year = int(parts[2])
    except ValueError:
        return None
    if not make or not model:
        return None

    canonical_key = build_vehicle_key(make, model, year)
    in_scope = (make in TARGET_OEMS) and (MODEL_YEAR_MIN <= year <= MODEL_YEAR_MAX)
    return {
        "vehicle_key": canonical_key,
        "make": make,
        "model": model,
        "year": year,
        "vin_decoded": vin_decoded,
        "in_poc_scope": in_scope,
    }


def _canonicalize_sub_query(
    sq: SubQuery,
    *,
    turn_id: str,
    retry_count: int,
    enable_graph_retriever: bool,
) -> SubQuery:
    """Normalize filters, datasource, and batch-scoped ID on a planned ``SubQuery``.

    Prefixing ``sq.id`` with ``turn_id`` and ``retry_count`` ensures that
    ``merge_context_node`` isolates the exact batch of ``EvidenceItem``s fetched
    in the current retry even though ``raw_context`` uses an ``operator.add``
    reducer across turns and retries.

    Args:
        sq: Raw ``SubQuery`` produced by the planner LLM.
        turn_id: Current turn identifier.
        retry_count: Current grader retry count.
        enable_graph_retriever: Feature flag controlling Phase 2 Graph access.

    Returns:
        Canonicalized ``SubQuery`` ready for ``Send()`` dispatch.
    """
    datasource = sq.datasource
    graph_intent = sq.graph_intent
    if datasource == "knowledge_graph" and not enable_graph_retriever:
        datasource = "qdrant_hybrid"
        graph_intent = None
    elif datasource != "knowledge_graph":
        graph_intent = None

    canon_makes = [
        m for raw in sq.makes if (m := canonicalize_make(raw)) is not None
    ]
    primary_make = canon_makes[0] if canon_makes else None
    canon_models = [
        m
        for raw in sq.models
        if (m := canonicalize_model(raw, make=primary_make)) is not None
    ]

    canon_vkeys: list[str] = []
    for raw_vk in sq.vehicle_keys:
        parsed = _parse_vehicle_key(raw_vk)
        canon_vkeys.append(parsed["vehicle_key"] if parsed else raw_vk.strip().upper())

    canon_dtcs = list(dict.fromkeys(code.strip().upper() for code in sq.dtc_codes if code.strip()))
    canon_campaigns: list[str] = []
    for raw_cid in sq.campaign_ids:
        canon = canonicalize_campaign_id(raw_cid)
        val = canon.campaign_id if canon is not None else raw_cid.strip().upper()
        if val and val not in canon_campaigns:
            canon_campaigns.append(val)

    scoped_id = f"{turn_id}:r{retry_count}:{sq.id}"
    return sq.model_copy(
        update={
            "id": scoped_id,
            "datasource": datasource,
            "graph_intent": graph_intent,
            "makes": list(dict.fromkeys(canon_makes)),
            "models": list(dict.fromkeys(canon_models)),
            "vehicle_keys": list(dict.fromkeys(canon_vkeys)),
            "dtc_codes": canon_dtcs,
            "campaign_ids": canon_campaigns,
        }
    )


def _coerce_evidence_items(items: list[Any] | None) -> list[EvidenceItem]:
    """Ensure a list of evidence objects are validated ``EvidenceItem`` models."""
    result: list[EvidenceItem] = []
    for item in items or []:
        if isinstance(item, EvidenceItem):
            result.append(item)
        elif isinstance(item, dict):
            result.append(EvidenceItem.model_validate(item))
    return result


def _coerce_urgent_advisories(advisories: list[Any] | None) -> list[UrgentAdvisory]:
    """Ensure a list of advisory objects are validated ``UrgentAdvisory`` models."""
    result: list[UrgentAdvisory] = []
    for adv in advisories or []:
        if isinstance(adv, UrgentAdvisory):
            result.append(adv)
        elif isinstance(adv, dict):
            result.append(UrgentAdvisory.model_validate(adv))
    return result


def _hoist_urgent_advisories(evidence_items: list[EvidenceItem]) -> list[dict[str, Any]]:
    """Deterministically extract ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE`` recalls.

    Guarantees 100% urgent advisory surfacing (PRD §6.2) independent of LLM
    drafting behavior.

    Args:
        evidence_items: Merged candidate evidence items from retrieval.

    Returns:
        Deduplicated list of serialized ``UrgentAdvisory`` dictionaries.
    """
    seen: set[tuple[str, str]] = set()
    advisories: list[dict[str, Any]] = []

    for item in evidence_items:
        if not (item.do_not_drive or item.park_outside):
            continue

        campaign_id = item.campaign_ids[0] if item.campaign_ids else item.source_id
        summary_snippet = item.text.strip().splitlines()[0][:240]

        advisory_types: list[str] = []
        if item.do_not_drive:
            advisory_types.append("DO_NOT_DRIVE")
        if item.park_outside:
            advisory_types.append("PARK_OUTSIDE")

        for adv_type in advisory_types:
            key = (adv_type, campaign_id)
            if key in seen:
                continue
            seen.add(key)
            advisories.append(
                UrgentAdvisory(
                    advisory_type=adv_type,  # type: ignore[arg-type]
                    campaign_id=campaign_id,
                    summary=summary_snippet,
                    source_url=item.source_url,
                    vehicle_keys=list(item.vehicle_keys),
                ).model_dump()
            )

    return advisories


def _append_trace(
    state: AgentState,
    node_name: str,
    *,
    models_used: dict[str, str] | None = None,
    datasources_queried: list[str] | None = None,
    sub_query_count: int | None = None,
    grader_retries: int | None = None,
    diy_repair_blocked: bool | None = None,
    urgent_banner_verified: bool | None = None,
) -> dict[str, Any]:
    """Return an updated copy of ``execution_trace`` with the current node recorded.

    Args:
        state: Current ``AgentState``.
        node_name: Name of the node completing execution.
        models_used: Optional mapping of role -> model ID to merge in.
        datasources_queried: Optional datasource names to merge into trace.
        sub_query_count: Optional count of sub-queries planned.
        grader_retries: Optional cumulative grader retry count.
        diy_repair_blocked: Optional flag indicating DIY guardrail trigger.
        urgent_banner_verified: Optional urgent banner verification status.

    Returns:
        New ``execution_trace`` dict ready to return in a node state update.
    """
    trace = dict(state.get("execution_trace") or {})
    route = list(trace.get("route_taken") or [])
    route.append(node_name)
    trace["route_taken"] = route

    merged_models = dict(trace.get("models_used") or {})
    if models_used:
        merged_models.update(models_used)
    trace["models_used"] = merged_models

    existing_ds = list(trace.get("datasources_queried") or [])
    if datasources_queried:
        for ds in datasources_queried:
            if ds not in existing_ds:
                existing_ds.append(ds)
    trace["datasources_queried"] = existing_ds

    if sub_query_count is not None:
        trace["sub_query_count"] = sub_query_count
    if grader_retries is not None:
        trace["grader_retries"] = grader_retries
    if diy_repair_blocked is not None:
        trace["diy_repair_blocked"] = diy_repair_blocked
    if urgent_banner_verified is not None:
        trace["urgent_banner_verified"] = urgent_banner_verified

    return trace


def _build_deterministic_abstention(abstention_reason: str) -> DraftOutput:
    """Build a fallback honest-abstention ``DraftOutput`` without LLM calls.

    Args:
        abstention_reason: Either ``"out_of_poc_scope"`` or
            ``"no_verified_evidence"``.

    Returns:
        Plain-language ``DraftOutput`` explaining the coverage boundary or
        absence of matching verified safety records.
    """
    oems = ", ".join(TARGET_OEMS)
    if abstention_reason == "out_of_poc_scope":
        return DraftOutput(
            human_summary=(
                f"This vehicle is outside the current AutoSafety Intelligence "
                f"coverage scope, which includes {MODEL_YEAR_MIN}–{MODEL_YEAR_MAX} "
                f"models from {oems}. For vehicles outside this range, please "
                f"check official recall status directly at NHTSA.gov/recalls."
            ),
            detailed_markdown=(
                f"### Coverage Notice\n"
                f"- **Supported OEMs:** {oems}\n"
                f"- **Supported Model Years:** {MODEL_YEAR_MIN}–{MODEL_YEAR_MAX}\n"
                f"- **Official Lookup:** Visit [NHTSA Recalls](https://www.nhtsa.gov/recalls) "
                f"with your 17-character VIN for complete federal recall coverage."
            ),
            follow_up_suggestions=[
                "Check recalls for a 2018–2026 Toyota, Honda, Ford, Chevrolet, Tesla, Hyundai, Kia, or Subaru.",
                "Look up an OBD-II trouble code such as P0301 or P0420.",
            ],
        )

    return DraftOutput(
        human_summary=(
            "I searched our indexed NHTSA recalls, investigations, dealer bulletins, "
            "and owner complaint records, but could not find verified safety evidence "
            "matching your request. Please double-check the vehicle year, make, and "
            "model or verify directly with your 17-character VIN at NHTSA.gov/recalls."
        ),
        detailed_markdown=(
            "### No Matching Verified Records Found\n"
            "- No official recalls, investigations, TSBs, or matching safety records "
            "passed verification for this query.\n"
            "- You can verify open recalls directly at "
            "[NHTSA.gov/recalls](https://www.nhtsa.gov/recalls)."
        ),
        follow_up_suggestions=[
            "Try providing the exact model year, make, and model (e.g., 2022 Ford F-150).",
            "Share a 17-character VIN or OBD-II fault code for a targeted lookup.",
        ],
    )


def _partition_evidence_by_authority(
    evidence_items: list[EvidenceItem],
) -> tuple[EvidenceByAuthority, list[CitationItem]]:
    """Partition verified evidence into the strict 4-tier authority contract.

    Also generates flat, 1-based ``CitationItem`` entries in authority-tier
    order so ``[1]``, ``[2]``, ... citations align consistently with the
    evidence cards in the UI.

    Args:
        evidence_items: Scrubbed, graded evidence items for the turn.

    Returns:
        Tuple of ``(EvidenceByAuthority, list[CitationItem])``.
    """
    buckets: dict[str, list[EvidenceItem]] = {
        tier: [] for tier in _AUTHORITY_ORDER
    }
    for item in evidence_items:
        buckets[item.source_authority].append(item)

    evidence_by_authority = EvidenceByAuthority(
        official_safety=buckets["official_safety"],
        dealer_bulletin=buckets["dealer_bulletin"],
        diagnostic_ref=buckets["diagnostic_ref"],
        owner_report=OwnerReportEvidence(items=buckets["owner_report"]),
    )

    citations: list[CitationItem] = []
    index = 1
    for tier in _AUTHORITY_ORDER:
        for item in buckets[tier]:
            first_line = item.text.strip().splitlines()[0] if item.text.strip() else ""
            title = first_line[:120] if first_line else f"{item.doc_type.upper()} {item.source_id}"
            citations.append(
                CitationItem(
                    index=index,
                    source_id=item.source_id,
                    doc_type=item.doc_type,
                    source_authority=item.source_authority,
                    title=title,
                    source_url=item.source_url,
                )
            )
            index += 1

    return evidence_by_authority, citations


# ---------------------------------------------------------------------------
# LangGraph Node Implementations (Nodes 1–11)
# ---------------------------------------------------------------------------


async def load_state_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 1: Initialize per-turn fields while preserving checkpointed session memory.

    Preserves ``messages``, ``active_vehicle``, ``graded_context``, and
    ``urgent_advisories`` across turns so follow-up questions can execute via
    ``direct_answer_node`` without re-querying Qdrant. Resets all transient
    per-turn counters and buffers.

    Args:
        state: Incoming ``AgentState`` (merged with checkpointer state if any).
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update initializing turn metadata and trace.
    """
    session_id = state.get("session_id") or str(uuid.uuid4())
    turn_id = state.get("turn_id") or str(uuid.uuid4())

    return {
        "session_id": session_id,
        "turn_id": turn_id,
        "messages": list(state.get("messages") or []),
        "active_vehicle": state.get("active_vehicle"),
        "graded_context": _coerce_evidence_items(state.get("graded_context")),
        "urgent_advisories": list(state.get("urgent_advisories") or []),
        "extracted_entities": {},
        "sub_queries": [],
        "retry_count": 0,
        "planner_feedback": None,
        "abstention_reason": None,
        "draft_human_summary": "",
        "draft_detailed_markdown": "",
        "follow_up_suggestions": [],
        "repair_count": 0,
        "guardrail_issues": [],
        "pii_redactions_applied": 0,
        "final_response": None,
        "execution_trace": {
            "started_at_monotonic": time.perf_counter(),
            "route_taken": ["load_state"],
            "datasources_queried": [],
            "sub_query_count": 0,
            "grader_retries": 0,
            "models_used": {},
            "diy_repair_blocked": False,
            "urgent_banner_verified": True,
        },
    }


async def intent_understand_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 2: Extract deterministic signals and classify user intent & safety.

    Runs local regex extraction (VINs, OBD-II codes, campaign IDs, years) and
    calls the pluggable ``IntentClassifier`` (``gemini-decision-1`` in v1) to
    detect jailbreaks and route the query.

    Args:
        state: Current ``AgentState``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with ``intent_label``, ``intent_confidence``,
        ``extracted_entities``, optional ``abstention_reason``, and trace.
    """
    user_query = state.get("user_query", "")
    extracted = extract_deterministic_entities(user_query)

    result = await deps.intent_classifier.classify_intent(
        user_query,
        conversation_history=state.get("messages"),
        active_vehicle=state.get("active_vehicle"),
    )

    intent_label = "jailbreak" if result.is_jailbreak else result.intent_label
    abstention_reason = "out_of_poc_scope" if intent_label == "out_of_poc_scope" else None

    update: dict[str, Any] = {
        "intent_label": intent_label,
        "intent_confidence": result.confidence,
        "extracted_entities": extracted,
        "abstention_reason": abstention_reason,
        "execution_trace": _append_trace(
            state,
            "intent_understand",
            models_used={"intent_classifier": deps.settings.decision_model},
        ),
    }

    # Clear prior turn's urgent advisories if this turn is out-of-scope so
    # unrelated warnings do not leak into an out-of-scope abstention.
    if intent_label in ("jailbreak", "out_of_domain", "out_of_poc_scope"):
        update["urgent_advisories"] = []
        update["graded_context"] = []

    return update


async def safe_refusal_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 3a: Deterministic refusal for jailbreaks and out-of-domain queries.

    Executes with zero LLM or retriever calls, immediately setting a polite,
    plain-language refusal and routing straight to ``persist_state_node``.

    Args:
        state: Current ``AgentState``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with refusal copy, ``response_status``, and trace.
    """
    intent = state.get("intent_label", "out_of_domain")
    is_jailbreak = intent == "jailbreak"

    if is_jailbreak:
        summary = (
            "I cannot fulfill that request. AutoSafety Intelligence is strictly "
            "designed to help with verified U.S. automotive safety information, "
            "including NHTSA recalls, investigations, dealer bulletins, and "
            "diagnostic trouble codes."
        )
        markdown = (
            "### Safety Scope Notice\n"
            "This assistant only answers vehicle safety and diagnostic research "
            "questions grounded in official NHTSA and manufacturer safety records."
        )
        status: ResponseStatus = "refused_safety"
    else:
        summary = (
            "I specialize in U.S. automotive safety—such as NHTSA recalls, "
            "investigations, Technical Service Bulletins (TSBs), owner complaints, "
            "and OBD-II trouble codes—so I cannot help with that topic."
        )
        markdown = (
            "### Supported Automotive Safety Topics\n"
            "- Open NHTSA recalls and Do Not Drive / Park Outside advisories\n"
            "- Manufacturer Technical Service Bulletins (TSBs)\n"
            "- OBD-II Diagnostic Trouble Codes (e.g., `P0301`, `P0420`)\n"
            "- Owner safety complaint patterns (2018–2026 supported OEMs)"
        )
        status = "abstained_out_of_scope"

    return {
        "draft_human_summary": summary,
        "draft_detailed_markdown": markdown,
        "follow_up_suggestions": [
            "Check open recalls for a 2022 Ford F-150 or 2023 Hyundai Santa Fe.",
            "Explain what OBD-II code P0301 means.",
        ],
        "response_status": status,
        "abstention_reason": intent,
        "graded_context": [],
        "urgent_advisories": [],
        "execution_trace": _append_trace(state, "safe_refusal"),
    }


async def direct_answer_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 3b: Answer a follow-up question directly from prior ``graded_context``.

    Uses the fast OpenRouter tier (``OPENROUTER_FAST_MODEL``) to synthesize a
    concise follow-up response without re-running Qdrant retrieval, then passes
    the draft to ``response_validator_node``.

    Args:
        state: Current ``AgentState`` containing non-empty ``graded_context``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with drafted follow-up text and ``direct_followup`` status.
    """
    graded = _coerce_evidence_items(state.get("graded_context"))
    advisories = _coerce_urgent_advisories(state.get("urgent_advisories"))

    user_prompt = build_direct_answer_user_prompt(
        user_query=state.get("user_query", ""),
        graded_context=graded,
        urgent_advisories=advisories,
        active_vehicle=state.get("active_vehicle"),
        conversation_history=state.get("messages"),
    )

    draft = await ainvoke_structured(
        deps.fast_llm,
        DraftOutput,
        DIRECT_ANSWER_SYSTEM_PROMPT,
        user_prompt,
    )

    return {
        "draft_human_summary": draft.human_summary,
        "draft_detailed_markdown": draft.detailed_markdown,
        "follow_up_suggestions": list(draft.follow_up_suggestions),
        "response_status": "direct_followup",
        "execution_trace": _append_trace(
            state,
            "direct_answer",
            models_used={"direct_answer": resolve_openrouter_model(deps.settings, "fast")},
        ),
    }


async def query_planner_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 4: Plan 1–4 targeted, canonicalized retrieval ``SubQuery`` objects.

    Invokes the advanced OpenRouter planner tier (``OPENROUTER_PLANNER_MODEL``)
    with structured ``QueryPlan`` output, canonicalizes all make/model/vehicle
    filters via ``src/ingestion/canonicalizer.py``, enforces Phase 1 datasource
    restrictions, and incorporates ``planner_feedback`` on retry iterations.

    Args:
        state: Current ``AgentState``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with canonicalized ``sub_queries``, updated
        ``active_vehicle`` (if resolved), and trace metadata.
    """
    retry_count = state.get("retry_count", 0)
    turn_id = state.get("turn_id", "turn")

    system_prompt = build_query_planner_system_prompt(
        enable_graph_retriever=deps.settings.enable_graph_retriever
    )
    user_prompt = build_query_planner_user_prompt(
        user_query=state.get("user_query", ""),
        extracted_entities=state.get("extracted_entities"),
        active_vehicle=state.get("active_vehicle"),
        conversation_history=state.get("messages"),
        retry_count=retry_count,
        planner_feedback=state.get("planner_feedback"),
    )

    plan = await ainvoke_structured(
        deps.planner_llm,
        QueryPlan,
        system_prompt,
        user_prompt,
    )

    canonical_queries = [
        _canonicalize_sub_query(
            sq,
            turn_id=turn_id,
            retry_count=retry_count,
            enable_graph_retriever=deps.settings.enable_graph_retriever,
        )
        for sq in plan.sub_queries
    ]

    active_vehicle = state.get("active_vehicle")
    if plan.resolved_vehicle_key:
        parsed = _parse_vehicle_key(
            plan.resolved_vehicle_key,
            vin_decoded=bool((active_vehicle or {}).get("vin_decoded", False)),
        )
        if parsed is not None:
            active_vehicle = parsed

    return {
        "sub_queries": canonical_queries,
        "active_vehicle": active_vehicle,
        "execution_trace": _append_trace(
            state,
            "query_planner",
            models_used={"planner": resolve_openrouter_model(deps.settings, "planner")},
            sub_query_count=len(canonical_queries),
        ),
    }


async def retrieve_worker_node(
    worker_state: dict[str, Any],
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 5a: Parallel ``Send()`` worker executing a single ``SubQuery``.

    Looks up the matching ``RetrieverAdapter`` in ``deps.retriever_registry``
    (e.g., ``qdrant_hybrid`` or ``vpic_vin``), applies ``worker_timeout_seconds``,
    stamps ``sub_query_id`` on each returned ``EvidenceItem``, and writes to
    ``raw_context`` (merged via ``operator.add``).

    Args:
        worker_state: Payload dispatched by ``fan_out_sub_queries`` containing
            ``sub_query``, ``session_id``, and ``turn_id``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update ``{"raw_context": list[EvidenceItem]}``.
    """
    raw_sq = worker_state["sub_query"]
    sub_query = (
        raw_sq if isinstance(raw_sq, SubQuery) else SubQuery.model_validate(raw_sq)
    )

    try:
        adapter = deps.retriever_registry.get(sub_query.datasource)
    except KeyError as exc:
        logger.warning("Skipping unregistered datasource=%r: %s", sub_query.datasource, exc)
        return {"raw_context": []}

    timeout_seconds = (
        max(deps.worker_timeout_seconds, deps.settings.graph_query_timeout_seconds)
        if sub_query.datasource == "knowledge_graph"
        else deps.worker_timeout_seconds
    )

    try:
        items = await asyncio.wait_for(
            adapter.retrieve(sub_query),
            timeout=timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Retriever timeout (%.1fs) for datasource=%r sub_query=%r",
            timeout_seconds,
            sub_query.datasource,
            sub_query.id,
        )
        return {"raw_context": []}
    except Exception as exc:
        logger.warning(
            "Retriever error for datasource=%r sub_query=%r: %s",
            sub_query.datasource,
            sub_query.id,
            exc,
        )
        return {"raw_context": []}

    stamped = [
        item.model_copy(update={"sub_query_id": sub_query.id})
        for item in items
    ]
    return {"raw_context": stamped}


def _dedupe_graph_relationships(
    relationships: list[GraphRelationship],
) -> list[GraphRelationship]:
    """Deduplicate ``GraphRelationship`` items by ``(source_id, relationship, target_id)``."""
    seen: set[tuple[str, str, str]] = set()
    unique: list[GraphRelationship] = []
    for rel in relationships:
        key = (rel.source_id, rel.relationship, rel.target_id)
        if key not in seen:
            seen.add(key)
            unique.append(rel)
    return unique


def _smart_merge_evidence(existing: EvidenceItem, incoming: EvidenceItem) -> EvidenceItem:
    """Merge duplicate ``(doc_type, source_id)`` evidence from Qdrant + Knowledge Graph.

    Keeps the richer (longer) grounded narrative text, higher ``retrieval_score``,
    OR-merged safety flags, unioned entity lists, and deduplicated
    ``graph_relationships``.
    """
    primary = incoming if len(incoming.text.strip()) > len(existing.text.strip()) else existing
    secondary = existing if primary is incoming else incoming

    merged_rels = _dedupe_graph_relationships(
        list(existing.graph_relationships) + list(incoming.graph_relationships)
    )
    return primary.model_copy(
        update={
            "retrieval_score": max(existing.retrieval_score, incoming.retrieval_score),
            "do_not_drive": existing.do_not_drive or incoming.do_not_drive,
            "park_outside": existing.park_outside or incoming.park_outside,
            "crash_flag": existing.crash_flag or incoming.crash_flag,
            "fire_flag": existing.fire_flag or incoming.fire_flag,
            "vehicle_keys": list(dict.fromkeys([*existing.vehicle_keys, *incoming.vehicle_keys])),
            "campaign_ids": list(dict.fromkeys([*existing.campaign_ids, *incoming.campaign_ids])),
            "dtc_codes": list(dict.fromkeys([*existing.dtc_codes, *incoming.dtc_codes])),
            "source_url": primary.source_url or secondary.source_url,
            "event_date": primary.event_date or secondary.event_date,
            "graph_relationships": merged_rels,
        }
    )


async def merge_context_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 5b: Fan-in node deduplicating retrieved items & hoisting urgent flags.

    Isolates the current batch's ``raw_context`` items by matching
    ``sub_query_id`` against ``state["sub_queries"]``, deduplicates by
    ``(doc_type, source_id)`` keeping the highest retrieval score, sorts
    descending by score, hoists ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE`` recalls into
    ``urgent_advisories``, and updates ``active_vehicle`` if vPIC decoded a VIN.

    Args:
        state: Current ``AgentState`` after parallel ``retrieve_worker`` fan-in.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with deduplicated ``graded_context``,
        ``urgent_advisories``, updated ``active_vehicle``, and trace.
    """
    sub_queries = list(state.get("sub_queries") or [])
    current_sq_ids = {sq.id for sq in sub_queries}
    all_raw = _coerce_evidence_items(state.get("raw_context"))

    batch_items = (
        [item for item in all_raw if item.sub_query_id in current_sq_ids]
        if current_sq_ids
        else all_raw
    )

    # Smart Merge by (doc_type, source_id): preserve richer text, higher score,
    # OR-merged safety flags, and unioned graph_relationships.
    deduped_map: dict[tuple[str, str], EvidenceItem] = {}
    for item in batch_items:
        key = (item.doc_type, item.source_id)
        existing = deduped_map.get(key)
        if existing is None:
            deduped_map[key] = item
        else:
            deduped_map[key] = _smart_merge_evidence(existing, item)

    merged = sorted(
        deduped_map.values(),
        key=lambda x: x.retrieval_score,
        reverse=True,
    )

    urgent_advisories = _hoist_urgent_advisories(merged)

    # If vPIC decoded a vehicle, reflect it in active_vehicle
    active_vehicle = state.get("active_vehicle")
    vpic_sq_ids = {sq.id for sq in sub_queries if sq.datasource == "vpic_vin"}
    for item in merged:
        if item.sub_query_id in vpic_sq_ids and item.vehicle_keys:
            parsed = _parse_vehicle_key(item.vehicle_keys[0], vin_decoded=True)
            if parsed is not None:
                active_vehicle = parsed
                break

    datasources = list(dict.fromkeys(sq.datasource for sq in sub_queries))

    return {
        "graded_context": merged,
        "urgent_advisories": urgent_advisories,
        "active_vehicle": active_vehicle,
        "execution_trace": _append_trace(
            state,
            "merge_context",
            datasources_queried=datasources,
        ),
    }


async def context_grader_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 6–7: Grade candidate chunks and gate sufficiency with a 3-retry loop.

    Calls the pluggable ``ContextGrader`` (``gemini-decision-1`` in v1):
    1. Scores each merged ``EvidenceItem`` on the 0..3 relevance rubric.
    2. Retains chunks with ``score >= deps.min_chunk_score`` (plus any urgent
       ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE`` recall so life-safety warnings are
       never dropped).
    3. Runs ``check_sufficiency`` on the retained set.
    4. On failure, increments ``retry_count`` and either populates
       ``planner_feedback`` (if ``retry_count < max_grader_retries``) or sets
       ``abstention_reason = "no_verified_evidence"`` (on retry exhaustion).

    Args:
        state: Current ``AgentState`` after ``merge_context_node``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with ``graded_context``, ``retry_count``,
        ``planner_feedback``, ``abstention_reason``, and trace.
    """
    user_query = state.get("user_query", "")
    candidates = _coerce_evidence_items(state.get("graded_context"))
    current_retry = state.get("retry_count", 0)
    max_retries = deps.settings.max_grader_retries

    retained: list[EvidenceItem] = []
    if candidates:
        grades = await deps.context_grader.grade_chunks(user_query, candidates)
        grade_map = {g.point_id: g for g in grades}

        for item in candidates:
            grade = grade_map.get(item.point_id)
            score = grade.score if grade is not None else 0
            is_urgent = item.do_not_drive or item.park_outside
            if score >= deps.min_chunk_score or is_urgent:
                retained.append(
                    item.model_copy(update={"grader_score": float(score)})
                )

    sufficiency = await deps.context_grader.check_sufficiency(user_query, retained)

    if sufficiency.is_sufficient and retained:
        return {
            "graded_context": retained,
            "planner_feedback": None,
            "abstention_reason": None,
            "execution_trace": _append_trace(
                state,
                "context_grader",
                models_used={"context_grader": deps.settings.decision_model},
                grader_retries=current_retry,
            ),
        }

    next_retry = current_retry + 1
    if next_retry < max_retries:
        feedback = (
            sufficiency.feedback
            or "Retrieved evidence did not sufficiently answer the query. "
            "Relax strict vehicle_key filters, broaden keywords, or query additional doc_types."
        )
        return {
            "graded_context": retained,
            "retry_count": next_retry,
            "planner_feedback": feedback,
            "abstention_reason": None,
            "execution_trace": _append_trace(
                state,
                "context_grader",
                models_used={"context_grader": deps.settings.decision_model},
                grader_retries=next_retry,
            ),
        }

    # Retry budget exhausted -> route to response_drafter in honest abstention mode
    return {
        "graded_context": retained,
        "retry_count": next_retry,
        "planner_feedback": None,
        "abstention_reason": "no_verified_evidence",
        "execution_trace": _append_trace(
            state,
            "context_grader",
            models_used={"context_grader": deps.settings.decision_model},
            grader_retries=next_retry,
        ),
    }


async def response_drafter_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 8: Synthesize ``human_summary`` + 4-tier ``detailed_markdown``.

    Supports three operating modes:
    - **Honest Abstention:** When ``abstention_reason`` is ``"out_of_poc_scope"``
      or ``"no_verified_evidence"``, sets the matching abstention status and
      drafts a transparent explanation (with deterministic fallback).
    - **Guardrail Repair:** When ``guardrail_issues`` is non-empty, passes the
      issues to the drafter LLM so it repairs the response and increments
      ``repair_count``.
    - **Grounded Synthesis:** Drafts a human-first answer citing verified
      evidence across the 4 authority tiers.

    Args:
        state: Current ``AgentState``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with drafted copy, ``repair_count``,
        ``response_status``, and trace.
    """
    graded = _coerce_evidence_items(state.get("graded_context"))
    advisories = _coerce_urgent_advisories(state.get("urgent_advisories"))
    abstention_reason = state.get("abstention_reason")
    guardrail_issues = list(state.get("guardrail_issues") or [])
    repair_count = state.get("repair_count", 0)

    is_repair_pass = bool(guardrail_issues)
    next_repair_count = repair_count + 1 if is_repair_pass else repair_count

    user_prompt = build_response_drafter_user_prompt(
        user_query=state.get("user_query", ""),
        graded_context=graded,
        urgent_advisories=advisories,
        active_vehicle=state.get("active_vehicle"),
        abstention_reason=abstention_reason,
        guardrail_issues=guardrail_issues,
        previous_draft_summary=state.get("draft_human_summary", ""),
    )

    try:
        draft = await ainvoke_structured(
            deps.drafter_llm,
            DraftOutput,
            RESPONSE_DRAFTER_SYSTEM_PROMPT,
            user_prompt,
        )
    except Exception as exc:
        if abstention_reason:
            logger.warning(
                "Drafter LLM failed during abstention (%s); using deterministic fallback.",
                exc,
            )
            draft = _build_deterministic_abstention(abstention_reason)
        else:
            raise

    if abstention_reason == "out_of_poc_scope":
        status: ResponseStatus = "abstained_out_of_scope"
    elif abstention_reason == "no_verified_evidence":
        status = "abstained_no_evidence"
    else:
        status = "answered"

    return {
        "draft_human_summary": draft.human_summary,
        "draft_detailed_markdown": draft.detailed_markdown,
        "follow_up_suggestions": list(draft.follow_up_suggestions),
        "repair_count": next_repair_count,
        "guardrail_issues": [],
        "response_status": status,
        "execution_trace": _append_trace(
            state,
            "response_drafter",
            models_used={"drafter": resolve_openrouter_model(deps.settings, "drafter")},
        ),
    }


async def response_validator_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 9: Validate draft with Microsoft Presidio, urgent banner, and DIY checks.

    Runs ``deps.guardrail_pipeline.validate(...)`` over ``draft_human_summary``,
    ``draft_detailed_markdown``, and ``owner_report`` evidence items.

    - If valid: commits the scrubbed text and evidence and clears ``guardrail_issues``.
    - If invalid and ``repair_count < max_validator_repairs``: populates
      ``guardrail_issues`` so ``route_after_validator`` triggers 1 repair pass
      back to ``response_drafter_node``.
    - If invalid and repair budget is exhausted: replaces the draft with a
      deterministic, PII-scrubbed, urgent-banner-verified safe fallback.

    Args:
        state: Current ``AgentState`` after ``response_drafter_node`` or
            ``direct_answer_node``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update with validated/scrubbed copy, redaction count,
        ``guardrail_issues``, and trace.
    """
    advisories = _coerce_urgent_advisories(state.get("urgent_advisories"))
    evidence = _coerce_evidence_items(state.get("graded_context"))

    validation = await deps.guardrail_pipeline.validate(
        user_query=state.get("user_query", ""),
        human_summary=state.get("draft_human_summary", ""),
        detailed_markdown=state.get("draft_detailed_markdown", ""),
        urgent_advisories=advisories,
        evidence_items=evidence,
    )

    repair_count = state.get("repair_count", 0)
    max_repairs = deps.settings.max_validator_repairs

    if validation.is_valid:
        return {
            "draft_human_summary": validation.human_summary,
            "draft_detailed_markdown": validation.detailed_markdown,
            "graded_context": validation.scrubbed_evidence,
            "pii_redactions_applied": validation.pii_redactions_applied,
            "guardrail_issues": [],
            "execution_trace": _append_trace(
                state,
                "response_validator",
                diy_repair_blocked=False,
                urgent_banner_verified=validation.urgent_banner_verified,
            ),
        }

    if repair_count < max_repairs:
        return {
            "draft_human_summary": validation.human_summary,
            "draft_detailed_markdown": validation.detailed_markdown,
            "graded_context": validation.scrubbed_evidence,
            "pii_redactions_applied": validation.pii_redactions_applied,
            "guardrail_issues": list(validation.issues),
            "execution_trace": _append_trace(
                state,
                "response_validator",
                diy_repair_blocked=validation.diy_repair_blocked,
                urgent_banner_verified=validation.urgent_banner_verified,
            ),
        }

    # Repair budget exhausted -> deterministic safe fallback with urgent banner
    fallback_summary, banner_ok = verify_urgent_advisory_banner(
        _SAFE_DIY_FALLBACK_SUMMARY, advisories
    )
    return {
        "draft_human_summary": fallback_summary,
        "draft_detailed_markdown": (
            "### Safety Guidance\n"
            "Step-by-step mechanical repair procedures are not provided by this "
            "assistant. Please work with an authorized dealership or certified "
            "technician for inspection and repair."
        ),
        "graded_context": validation.scrubbed_evidence,
        "pii_redactions_applied": validation.pii_redactions_applied,
        "guardrail_issues": [],
        "response_status": "refused_safety",
        "execution_trace": _append_trace(
            state,
            "response_validator",
            diy_repair_blocked=True,
            urgent_banner_verified=banner_ok,
        ),
    }


async def persist_state_node(
    state: AgentState,
    deps: GraphDependencies,
) -> dict[str, Any]:
    """Node 10: Assemble final ``ChatResponse`` and update windowed session history.

    Constructs the standardized Pydantic ``ChatResponse`` (guaranteeing
    ``human_summary`` is serialized as the very first field), partitions
    evidence into the strict 4-tier ``EvidenceByAuthority`` structure, generates
    numbered ``CitationItem`` entries, computes total turn latency, and appends
    the user + assistant turn to ``messages``.

    Args:
        state: Current ``AgentState`` after ``response_validator_node`` or
            ``safe_refusal_node``.
        deps: Injected ``GraphDependencies``.

    Returns:
        Partial state update containing ``final_response`` (serialized
        ``ChatResponse`` dict), updated ``messages``, and final ``execution_trace``.
    """
    trace_dict = _append_trace(state, "persist_state")
    started_at = trace_dict.get("started_at_monotonic")
    latency_ms = (
        round((time.perf_counter() - started_at) * 1000.0, 2)
        if isinstance(started_at, (int, float))
        else 0.0
    )

    graded = _coerce_evidence_items(state.get("graded_context"))
    advisories = _coerce_urgent_advisories(state.get("urgent_advisories"))
    evidence_by_authority, citations = _partition_evidence_by_authority(graded)
    surviving_graph_relationships = _dedupe_graph_relationships(
        [rel for item in graded for rel in item.graph_relationships]
    )

    disclaimers = [STANDARD_SAFETY_DISCLAIMER]
    if evidence_by_authority.owner_report.items:
        disclaimers.append(_UNVERIFIED_OWNER_REPORT_DISCLAIMER)

    raw_vehicle = state.get("active_vehicle")
    vehicle_context = (
        VehicleContext.model_validate(raw_vehicle) if raw_vehicle else None
    )

    execution_trace_model = (
        ExecutionTrace(
            route_taken=list(trace_dict.get("route_taken") or []),
            datasources_queried=list(trace_dict.get("datasources_queried") or []),
            sub_query_count=int(trace_dict.get("sub_query_count") or 0),
            grader_retries=int(trace_dict.get("grader_retries") or 0),
            models_used=dict(trace_dict.get("models_used") or {}),
            latency_ms=latency_ms,
        )
        if deps.settings.expose_execution_trace
        else None
    )

    guardrails = GuardrailReport(
        intent_label=state.get("intent_label", "safety_query"),
        intent_confidence=float(state.get("intent_confidence", 1.0)),
        pii_redactions_applied=int(state.get("pii_redactions_applied", 0)),
        urgent_banner_verified=bool(trace_dict.get("urgent_banner_verified", True)),
        diy_repair_blocked=bool(trace_dict.get("diy_repair_blocked", False)),
        abstention_reason=state.get("abstention_reason"),
    )

    human_summary = state.get("draft_human_summary", "").strip()
    chat_response = ChatResponse(
        human_summary=human_summary,
        session_id=state.get("session_id", ""),
        turn_id=state.get("turn_id", ""),
        status=state.get("response_status", "answered"),
        data_as_of=deps.settings.data_as_of,
        urgent_advisories=advisories,
        vehicle_context=vehicle_context,
        answer=AnswerBody(
            detailed_markdown=state.get("draft_detailed_markdown", ""),
            disclaimers=disclaimers,
        ),
        evidence_by_authority=evidence_by_authority,
        citations=citations,
        graph_relationships=surviving_graph_relationships,
        guardrails=guardrails,
        follow_up_suggestions=list(state.get("follow_up_suggestions") or []),
        execution_trace=execution_trace_model,
    )

    # Append current turn to windowed session message history
    updated_messages = list(state.get("messages") or [])
    updated_messages.append({"role": "user", "content": state.get("user_query", "")})
    updated_messages.append({"role": "assistant", "content": human_summary})
    if len(updated_messages) > deps.max_history_messages:
        updated_messages = updated_messages[-deps.max_history_messages :]

    trace_dict["latency_ms"] = latency_ms

    return {
        "messages": updated_messages,
        "final_response": chat_response.model_dump(),
        "execution_trace": trace_dict,
    }
