"""Pure conditional routing functions for the AutoSafety Intelligence LangGraph.

All routers in this module are side-effect-free functions of ``AgentState`` so
every branch of the 9-node state machine can be unit-tested deterministically
without invoking LLMs, Qdrant, or a checkpointer.
"""

from __future__ import annotations

from typing import Literal

from langgraph.types import Send

from rag.state import AgentState

IntentRoute = Literal[
    "safe_refusal",
    "direct_answer",
    "query_planner",
    "response_drafter",
]
GraderRoute = Literal["query_planner", "response_drafter"]
ValidatorRoute = Literal["response_drafter", "persist_state"]


def route_after_intent(state: AgentState) -> IntentRoute:
    """Dispatch the turn after ``intent_understand`` based on intent and prior context.

    Routing rules (System Design §3 & §6.3):
    - ``jailbreak`` or ``out_of_domain`` -> ``"safe_refusal"`` (skips planner & retrieval).
    - ``out_of_poc_scope`` -> ``"response_drafter"`` (honest scope abstention).
    - ``followup_in_context`` with non-empty prior ``graded_context`` -> ``"direct_answer"``.
    - ``safety_query`` (or follow-up without prior evidence) -> ``"query_planner"``.

    Args:
        state: Current LangGraph ``AgentState`` after ``intent_understand``.

    Returns:
        Name of the next node to execute.
    """
    intent = state.get("intent_label", "safety_query")

    if intent in ("jailbreak", "out_of_domain"):
        return "safe_refusal"

    if intent == "out_of_poc_scope":
        return "response_drafter"

    if intent == "followup_in_context" and bool(state.get("graded_context")):
        return "direct_answer"

    return "query_planner"


def fan_out_sub_queries(state: AgentState) -> list[Send] | Literal["merge_context"]:
    """Fan out planned ``SubQuery`` objects to parallel ``retrieve_worker`` nodes.

    Uses LangGraph's ``Send()`` API so 1..N retrieval workers (Qdrant Hybrid,
    vPIC VIN, or Phase 2 Graph) execute concurrently and write into the
    ``operator.add``-reduced ``raw_context`` state field.

    Args:
        state: Current LangGraph ``AgentState`` after ``query_planner``.

    Returns:
        A list of ``Send("retrieve_worker", ...)`` instructions, or
        ``"merge_context"`` as a defensive fallback if ``sub_queries`` is empty.
    """
    sub_queries = state.get("sub_queries") or []
    if not sub_queries:
        return "merge_context"

    session_id = state.get("session_id", "")
    turn_id = state.get("turn_id", "")
    return [
        Send(
            "retrieve_worker",
            {
                "sub_query": sq,
                "session_id": session_id,
                "turn_id": turn_id,
            },
        )
        for sq in sub_queries
    ]


def route_after_grader(
    state: AgentState,
    *,
    max_retries: int = 3,
) -> GraderRoute:
    """Decide whether to retry query planning or proceed to response drafting.

    Routing rules (System Design §6.6):
    - If ``abstention_reason`` is set (e.g., retry budget exhausted) -> ``"response_drafter"``.
    - If ``planner_feedback`` is non-empty and ``retry_count < max_retries`` ->
      loop back to ``"query_planner"`` for query reformulation.
    - Otherwise (context passed sufficiency) -> ``"response_drafter"``.

    Args:
        state: Current LangGraph ``AgentState`` after ``context_grader``.
        max_retries: Maximum allowed grader-to-planner retries (default ``3``).

    Returns:
        ``"query_planner"`` to retry retrieval, or ``"response_drafter"`` to draft.
    """
    if state.get("abstention_reason"):
        return "response_drafter"

    retry_count = state.get("retry_count", 0)
    planner_feedback = state.get("planner_feedback")
    if planner_feedback and retry_count < max_retries:
        return "query_planner"

    return "response_drafter"


def route_after_validator(
    state: AgentState,
    *,
    max_repairs: int = 1,
) -> ValidatorRoute:
    """Decide whether to trigger a guardrail repair pass or persist the response.

    Routing rules (System Design §6.8):
    - If ``guardrail_issues`` is non-empty and ``repair_count < max_repairs`` ->
      loop back to ``"response_drafter"`` for a single repair pass.
    - Otherwise -> ``"persist_state"``.

    Args:
        state: Current LangGraph ``AgentState`` after ``response_validator``.
        max_repairs: Maximum allowed validator-to-drafter repair passes (default ``1``).

    Returns:
        ``"response_drafter"`` for repair, or ``"persist_state"`` to finalize.
    """
    issues = state.get("guardrail_issues") or []
    repair_count = state.get("repair_count", 0)
    if issues and repair_count < max_repairs:
        return "response_drafter"
    return "persist_state"
