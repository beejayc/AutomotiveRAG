"""Shared LangGraph state definition for the AutoSafety Intelligence RAG graph."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from rag.schemas import EvidenceItem, IntentLabel, ResponseStatus, SubQuery


class AgentState(TypedDict, total=False):
    """Shared state passed across all 9 LangGraph nodes (System Design §5)."""

    # Identifiers & conversation
    session_id: str
    turn_id: str
    user_query: str
    messages: list[dict[str, str]]
    active_vehicle: dict[str, Any] | None

    # Intent & routing
    intent_label: IntentLabel
    intent_confidence: float
    extracted_entities: dict[str, Any]

    # Planning & retrieval
    sub_queries: list[SubQuery]
    raw_context: Annotated[list[EvidenceItem], operator.add]
    graded_context: list[EvidenceItem]
    urgent_advisories: list[dict[str, Any]]

    # Retry loop & abstention
    retry_count: int
    planner_feedback: str | None
    abstention_reason: str | None

    # Drafting & validation
    draft_human_summary: str
    draft_detailed_markdown: str
    follow_up_suggestions: list[str]
    repair_count: int
    guardrail_issues: list[str]
    pii_redactions_applied: int

    # Final output & telemetry
    response_status: ResponseStatus
    final_response: dict[str, Any] | None
    execution_trace: dict[str, Any]
