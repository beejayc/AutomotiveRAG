"""Pluggable LLM and calibrated decision protocol interfaces."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from rag.schemas import EvidenceItem, IntentLabel


class IntentResult(BaseModel):
    """Output of intent classification and jailbreak detection."""

    intent_label: IntentLabel
    is_jailbreak: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


class ChunkGrade(BaseModel):
    """Relevance grade (0..3) assigned to a single retrieved EvidenceItem."""

    point_id: str
    score: int = Field(ge=0, le=3)
    confidence: float = Field(ge=0.0, le=1.0)
    expected_score: float | None = None


class SufficiencyResult(BaseModel):
    """Whether retained graded evidence is sufficient to answer the user query."""

    is_sufficient: bool
    confidence: float = Field(ge=0.0, le=1.0)
    feedback: str | None = None


class SafetyCheckResult(BaseModel):
    """Output of the response safety / fabricated DIY repair check."""

    is_safe: bool
    has_diy_repair: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str | None = None


@runtime_checkable
class IntentClassifier(Protocol):
    """Pluggable interface for domain intent routing and jailbreak detection."""

    async def classify_intent(
        self,
        user_query: str,
        *,
        conversation_history: list[dict[str, str]] | None = None,
        active_vehicle: dict[str, Any] | None = None,
    ) -> IntentResult: ...


@runtime_checkable
class ContextGrader(Protocol):
    """Pluggable interface for per-chunk relevance grading and sufficiency checks."""

    async def grade_chunks(
        self,
        user_query: str,
        chunks: list[EvidenceItem],
    ) -> list[ChunkGrade]: ...

    async def check_sufficiency(
        self,
        user_query: str,
        graded_chunks: list[EvidenceItem],
    ) -> SufficiencyResult: ...


@runtime_checkable
class SafetyDecisionChecker(Protocol):
    """Pluggable interface for checking drafted responses for unsafe DIY instructions."""

    async def check_safety(
        self,
        user_query: str,
        draft_text: str,
    ) -> SafetyCheckResult: ...
