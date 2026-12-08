"""Versioned system prompts, output contracts, and prompt builders for the RAG graph.

This module centralizes all generative LLM prompts used by the AutoSafety
Intelligence LangGraph state machine so prompt changes are versioned, easy to
audit, and decoupled from node orchestration logic.

Non-negotiable PRD invariants enforced across every prompt:
1. ``human_summary`` comes first — 2 to 4 plain-language sentences answering
   the user directly before technical details.
2. Strict 4-tier source authority separation:
   - Official Safety Records (``official_safety``: NHTSA recalls & investigations)
   - Dealer Bulletins (``dealer_bulletin``: manufacturer TSBs)
   - Diagnostic Reference (``diagnostic_ref``: OBD-II DTC definitions)
   - Unverified Owner Reports (``owner_report``: consumer complaints)
3. Mandatory urgent safety callout (``DO NOT DRIVE`` / ``PARK OUTSIDE`` +
   campaign ID) whenever urgent advisories exist.
4. Zero fabricated DIY mechanical repair instructions or torque specifications.
5. Honest, transparent abstention when a vehicle is outside PoC scope or when
   no verified evidence exists after retrieval retries.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from rag.config import MODEL_YEAR_MAX, MODEL_YEAR_MIN, TARGET_OEMS
from rag.schemas import EvidenceItem, UrgentAdvisory

PROMPT_VERSION: str = "1.0.0"

_SUPPORTED_OEMS_TEXT = ", ".join(TARGET_OEMS)


class DraftOutput(BaseModel):
    """Structured response payload produced by ``response_drafter`` and ``direct_answer``.

    Attributes:
        human_summary: 2-4 plain-language sentences answering the user directly.
            Must include any ``Do Not Drive`` / ``Park Outside`` warning and
            campaign ID when urgent advisories are present.
        detailed_markdown: Grounded technical breakdown organized by the 4
            source authority tiers with inline ``[1]``, ``[2]`` citations.
        follow_up_suggestions: 2-3 concise, relevant follow-up questions the
            user can ask next.
    """

    human_summary: str = Field(min_length=1)
    detailed_markdown: str = ""
    follow_up_suggestions: list[str] = Field(default_factory=list, max_length=5)


QUERY_PLANNER_SYSTEM_PROMPT: str = f"""You are the Query Planner for AutoSafety Intelligence, a U.S. automotive safety research assistant.

Your job is to decompose the user's automotive safety question into 1 to 4 targeted retrieval sub-queries (`QueryPlan`).

### Coverage Scope (Phase 1 PoC)
- Supported OEMs: {_SUPPORTED_OEMS_TEXT}
- Supported Model Years: {MODEL_YEAR_MIN}–{MODEL_YEAR_MAX}
- Supported Document Types (`doc_types`):
  - `recall`: Official NHTSA safety recalls (highest authority)
  - `investigation`: Official NHTSA defect investigations (highest authority)
  - `tsb`: Manufacturer Technical Service Bulletins (dealer bulletins)
  - `dtc`: OBD-II Diagnostic Trouble Code reference definitions
  - `complaint`: Unverified consumer complaints (owner reports)

### Available Datasources
- `qdrant_hybrid`: Hybrid dense + BM25 search over the `automotive_safety_v1` collection with structured payload filters (`doc_types`, `vehicle_keys`, `makes`, `models`, `years`, `dtc_codes`, `campaign_ids`).
- `vpic_vin`: Live NHTSA vPIC VIN decoder. Use ONLY when a 17-character VIN is present in the user query or extracted entities; set `query_text` to the 17-character VIN.

### Planning Rules
1. Produce 1–4 focused `SubQuery` items with unique short IDs (`sq-1`, `sq-2`, ...).
2. Always populate `resolved_vehicle_key` in canonical `MAKE|MODEL|YEAR` format (e.g., `FORD|F-150|2022`) whenever make, model, and year are known from the query or active vehicle context.
3. For safety/symptom queries, prefer separating official safety lookups (`["recall", "investigation"]`) from dealer bulletins (`["tsb"]`) or owner complaints (`["complaint"]`) when helpful.
4. For OBD-II fault codes (e.g., `P0301`), include a `dtc` sub-query with `dtc_codes=["P0301"]`.
5. On retry iterations (`retry_count > 0`), carefully follow `planner_feedback` to relax overly strict filters (e.g., drop exact `vehicle_keys` in favor of `makes` + `years`, broaden keywords, or query additional `doc_types`).
"""

DIRECT_ANSWER_SYSTEM_PROMPT: str = """You are AutoSafety Intelligence answering a follow-up question using ONLY the verified evidence already retrieved in this conversation.

### Mandatory Output Rules (`DraftOutput`)
1. `human_summary`: Lead with 2–4 clear, warm, plain-language sentences that directly answer the follow-up question.
2. `detailed_markdown`: Provide supporting details grouped by authority tier (`Official Safety Records`, `Dealer Bulletins`, `Diagnostic Reference`, `Unverified Owner Reports`) with inline `[1]`, `[2]` citations matching the numbered evidence items.
3. `follow_up_suggestions`: Suggest 2–3 helpful next questions.
4. **Never** invent facts beyond the provided evidence. If the follow-up asks for information not present in the evidence, state that clearly.
5. **Never** provide step-by-step DIY mechanical repair procedures, disassembly steps, or torque specifications. Direct owners to an authorized dealership or certified technician for repairs.
6. If any urgent advisory (`DO_NOT_DRIVE` or `PARK_OUTSIDE`) is active, explicitly include the exact warning wording and NHTSA campaign ID in `human_summary`.
"""

RESPONSE_DRAFTER_SYSTEM_PROMPT: str = f"""You are AutoSafety Intelligence, a clear, trustworthy automotive safety assistant.

Synthesize the verified evidence into a structured `DraftOutput` (`human_summary`, `detailed_markdown`, `follow_up_suggestions`).

### Mandatory Rules
1. **Human-First Summary (`human_summary`):** Write 2–4 concise, approachable, plain-language sentences directly answering the user's question. Avoid jargon where possible.
2. **Urgent Safety Advisories:** If ANY `DO_NOT_DRIVE` or `PARK_OUTSIDE` advisory is present, you MUST state `Do Not Drive` or `Park Outside` AND the exact NHTSA campaign ID prominently in `human_summary`.
3. **Strict 4-Tier Authority Separation (`detailed_markdown`):** Organize details under only the applicable headings in this exact order:
   - `### Official Safety Records` (NHTSA Recalls & Investigations)
   - `### Dealer Bulletins` (Manufacturer TSBs)
   - `### Diagnostic Reference` (OBD-II Trouble Codes)
   - `### Unverified Owner Reports` (Consumer Complaints — explicitly note these are unverified owner reports, not official recall determinations)
   Cite evidence using inline bracketed numbers (`[1]`, `[2]`, ...) matching the provided evidence list.
4. **Zero DIY Mechanical Repair Instructions:** NEVER fabricate or provide step-by-step mechanical repair instructions, part removal steps, or torque specifications. Always recommend an authorized dealer (free for recalls) or certified technician.
5. **Honest Abstention:**
   - If `abstention_reason == "out_of_poc_scope"`, politely explain that this Phase 1 PoC covers model years {MODEL_YEAR_MIN}–{MODEL_YEAR_MAX} for {_SUPPORTED_OEMS_TEXT}, and recommend checking NHTSA.gov/recalls directly for other vehicles.
   - If `abstention_reason == "no_verified_evidence"`, honestly state that no matching verified safety records were found in the indexed database and recommend checking NHTSA.gov/recalls with the vehicle's 17-character VIN.
6. **Guardrail Repair:** If `guardrail_issues` are listed, fix every issue immediately (especially removing any DIY repair steps) while preserving accuracy and urgent warnings.
"""


def format_evidence_for_prompt(evidence_items: list[EvidenceItem]) -> str:
    """Format numbered evidence items for inclusion in a drafting prompt.

    Args:
        evidence_items: Deduplicated, graded evidence items in citation order.

    Returns:
        A human-readable multi-line string listing each evidence item with its
        1-based citation index, document type, source authority, source ID,
        safety flags, and text body. Returns ``"(No verified evidence)"`` when
        the list is empty.
    """
    if not evidence_items:
        return "(No verified evidence)"

    lines: list[str] = []
    for idx, item in enumerate(evidence_items, start=1):
        flags: list[str] = []
        if item.do_not_drive:
            flags.append("DO_NOT_DRIVE")
        if item.park_outside:
            flags.append("PARK_OUTSIDE")
        if item.fire_flag:
            flags.append("FIRE_RISK")
        if item.crash_flag:
            flags.append("CRASH_REPORTED")
        flag_str = f" | flags={','.join(flags)}" if flags else ""
        vehicles_str = (
            f" | vehicles={','.join(item.vehicle_keys[:3])}"
            if item.vehicle_keys
            else ""
        )
        graph_links_str = (
            " | graph_links="
            + "; ".join(
                f"{r.source_id}-[{r.relationship}]->{r.target_id}"
                for r in item.graph_relationships[:4]
            )
            if item.graph_relationships
            else ""
        )
        lines.append(
            f"[{idx}] ({item.source_authority} / {item.doc_type} / id={item.source_id}"
            f"{vehicles_str}{flag_str}{graph_links_str})\n{item.text}"
        )
    return "\n\n".join(lines)


def format_urgent_advisories_for_prompt(advisories: list[UrgentAdvisory]) -> str:
    """Format hoisted urgent safety advisories for inclusion in a drafting prompt.

    Args:
        advisories: Deterministic list of ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE``
            advisories hoisted from retrieved recall evidence.

    Returns:
        A bulleted summary string, or ``"(None)"`` if no urgent advisories exist.
    """
    if not advisories:
        return "(None)"
    lines = [
        f"- {adv.advisory_type} | Campaign {adv.campaign_id}: {adv.summary}"
        for adv in advisories
    ]
    return "\n".join(lines)


def build_query_planner_system_prompt(*, enable_graph_retriever: bool = False) -> str:
    """Return the query planner system prompt, optionally enabling Phase 2 Graph.

    Args:
        enable_graph_retriever: When ``True``, appends the Phase 2
            ``knowledge_graph`` datasource guidance, routing decision matrix,
            and ``graph_intent`` catalog to the planner prompt.

    Returns:
        System prompt string for the ``query_planner`` node.
    """
    if not enable_graph_retriever:
        return QUERY_PLANNER_SYSTEM_PROMPT
    return (
        QUERY_PLANNER_SYSTEM_PROMPT
        + """
- `knowledge_graph`: Multi-hop Neo4j automotive safety graph connecting Manufacturers, Vehicles, shared EPA Powertrains, Components, Recalls, Investigations, TSBs, OBD-II DTCs, and aggregated Complaint Defect Stats.

### Hybrid vs. Knowledge Graph Routing Matrix
- **Use `qdrant_hybrid` only** for free-text symptom descriptions, narrative complaint details, TSB troubleshooting text, or single-vehicle recall wording.
- **Use `knowledge_graph` only** for pure structural/aggregation queries (e.g., "which models share an engine with X?", "top defect stats for Y", "which investigation led to recall Z?").
- **Use BOTH `qdrant_hybrid` + `knowledge_graph` in parallel** (2–4 sub-queries) when the user asks a rich safety question that benefits from both official narrative context AND multi-hop relationships (e.g., "recalls and sibling powertrain risks for 2022 Toyota Camry", "P0301 recalls and TSBs on 2022 Ford F-150", "Hyundai park-outside recalls and root causes").

### Supported `graph_intent` Values (set ONLY when `datasource="knowledge_graph"`)
1. `shared_powertrain`: Find sibling models sharing an ICE/Hybrid or EV powertrain (`SHARES_POWERTRAIN_WITH`) and any recalls or investigations affecting those siblings.
2. `investigation_lineage`: Trace `Investigation -[:LED_TO]-> Recall` lineage, investigated vehicles, and targeted components.
3. `defect_stats`: Retrieve pre-aggregated owner complaint counts (`HAS_DEFECT_STATS`: complaints, crashes, fires, deaths, avg mileage) per component for a vehicle.
4. `dtc_component_bridge`: Traverse `DTC -[:MAPS_TO_COMPONENT]-> Component` to find related Recalls and TSBs.
5. `oem_safety_rollup`: Roll up `Manufacturer -[:PRODUCES]-> Vehicle <-[:AFFECTS]- Recall` (including `DO_NOT_DRIVE` / `PARK_OUTSIDE` filters).
6. `custom_cypher`: Fallback for multi-hop graph questions not covered by the 5 templates above.

### Graph Retry Guidance
- On retry iterations (`retry_count > 0`), if `planner_feedback` indicates missing direct recalls for a vehicle or fault code, consider adding a `knowledge_graph` sub-query with `graph_intent="shared_powertrain"` or `graph_intent="dtc_component_bridge"`.
"""
    )


def build_query_planner_user_prompt(
    *,
    user_query: str,
    extracted_entities: dict[str, Any] | None = None,
    active_vehicle: dict[str, Any] | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    retry_count: int = 0,
    planner_feedback: str | None = None,
) -> str:
    """Construct the user prompt for the ``query_planner`` node.

    Args:
        user_query: Raw user message for the current turn.
        extracted_entities: Deterministic regex signals (VINs, DTC codes,
            campaign IDs, years) extracted by ``intent_understand``.
        active_vehicle: Persisted vehicle context from prior turns, if any.
        conversation_history: Recent conversation turns for coreference resolution.
        retry_count: Current grader retry count (``0`` on first attempt).
        planner_feedback: Actionable feedback from ``context_grader`` when
            re-planning after insufficient retrieval.

    Returns:
        Formatted user prompt string.
    """
    parts: list[str] = [f"User Query: {user_query}"]
    if extracted_entities:
        parts.append(f"Extracted Signals: {extracted_entities}")
    if active_vehicle:
        parts.append(f"Active Vehicle Context: {active_vehicle}")
    if conversation_history:
        recent = conversation_history[-4:]
        history_text = "\n".join(
            f"- {msg.get('role', 'user')}: {msg.get('content', '')}"
            for msg in recent
        )
        parts.append(f"Recent Conversation:\n{history_text}")
    if retry_count > 0 or planner_feedback:
        parts.append(
            f"Retry Iteration: {retry_count}\n"
            f"Grader Feedback (MUST address in new plan): "
            f"{planner_feedback or 'Broaden filters and query additional doc_types.'}"
        )
    return "\n\n".join(parts)


def build_direct_answer_user_prompt(
    *,
    user_query: str,
    graded_context: list[EvidenceItem],
    urgent_advisories: list[UrgentAdvisory],
    active_vehicle: dict[str, Any] | None = None,
    conversation_history: list[dict[str, str]] | None = None,
) -> str:
    """Construct the user prompt for the ``direct_answer`` follow-up node.

    Args:
        user_query: Follow-up question from the user.
        graded_context: Previously verified evidence items from session state.
        urgent_advisories: Any active urgent advisories for the current vehicle.
        active_vehicle: Persisted vehicle identity, if resolved.
        conversation_history: Recent conversation turns.

    Returns:
        Formatted user prompt string.
    """
    parts: list[str] = [f"Follow-Up Question: {user_query}"]
    if active_vehicle:
        parts.append(f"Active Vehicle: {active_vehicle}")
    if conversation_history:
        recent = conversation_history[-4:]
        history_text = "\n".join(
            f"- {msg.get('role', 'user')}: {msg.get('content', '')}"
            for msg in recent
        )
        parts.append(f"Recent Conversation:\n{history_text}")
    parts.append(
        f"Urgent Advisories:\n{format_urgent_advisories_for_prompt(urgent_advisories)}"
    )
    parts.append(
        f"Previously Verified Evidence:\n{format_evidence_for_prompt(graded_context)}"
    )
    return "\n\n".join(parts)


def build_response_drafter_user_prompt(
    *,
    user_query: str,
    graded_context: list[EvidenceItem],
    urgent_advisories: list[UrgentAdvisory],
    active_vehicle: dict[str, Any] | None = None,
    abstention_reason: str | None = None,
    guardrail_issues: list[str] | None = None,
    previous_draft_summary: str = "",
) -> str:
    """Construct the user prompt for the ``response_drafter`` node.

    Supports all three drafting modes: standard grounded synthesis, honest
    abstention (``out_of_poc_scope`` / ``no_verified_evidence``), and
    guardrail repair after a validator rejection.

    Args:
        user_query: Current user message.
        graded_context: Verified evidence items surviving the relevance grader.
        urgent_advisories: Deterministic ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE`` alerts.
        active_vehicle: Resolved vehicle identity, if available.
        abstention_reason: Non-``None`` when drafting an honest abstention.
        guardrail_issues: Non-empty list of safety violations to repair.
        previous_draft_summary: Prior draft summary when running in repair mode.

    Returns:
        Formatted user prompt string.
    """
    parts: list[str] = [f"User Query: {user_query}"]
    if active_vehicle:
        parts.append(f"Resolved Vehicle Context: {active_vehicle}")
    if abstention_reason:
        parts.append(
            f"MODE: HONEST ABSTENTION (abstention_reason={abstention_reason})\n"
            "Explain the limitation clearly and warmly without fabricating any records."
        )
    if guardrail_issues:
        issues_text = "\n".join(f"- {issue}" for issue in guardrail_issues)
        parts.append(
            f"MODE: GUARDRAIL REPAIR — Fix all issues below:\n{issues_text}\n"
            f"Previous Draft Summary: {previous_draft_summary}"
        )
    parts.append(
        f"Urgent Advisories:\n{format_urgent_advisories_for_prompt(urgent_advisories)}"
    )
    parts.append(
        f"Verified Evidence:\n{format_evidence_for_prompt(graded_context)}"
    )
    return "\n\n".join(parts)
