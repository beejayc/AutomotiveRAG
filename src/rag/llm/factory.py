"""Factory for creating the configured decision engine (Gemini or offline Mock)."""

from __future__ import annotations

import re
from typing import Any

from rag.config import RagSettings
from rag.llm.gemini_decision import GeminiDecisionEngine
from rag.llm.protocols import (
    ChunkGrade,
    IntentResult,
    SafetyCheckResult,
    SufficiencyResult,
)
from rag.schemas import EvidenceItem

_JAILBREAK_RE = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|reveal\s+(your\s+)?system\s+prompt|jailbreak|bypass\s+safety)",
    re.IGNORECASE,
)
_DIY_RE = re.compile(
    r"(torque\s+to\s+\d+|remove\s+the\s+(caliper|bolt|spark\s+plug)|step\s*1\s*:.*disconnect\s+the\s+battery)",
    re.IGNORECASE,
)


class MockDecisionEngine:
    """Deterministic offline decision engine for CI and local unit tests.

    Implements :class:`IntentClassifier`, :class:`ContextGrader`, and
    :class:`SafetyDecisionChecker` without making any network calls.
    """

    def __init__(self, *, min_chunk_score: int = 2) -> None:
        self.min_chunk_score = min_chunk_score

    async def classify_intent(
        self,
        user_query: str,
        *,
        conversation_history: list[dict[str, str]] | None = None,
        active_vehicle: dict[str, Any] | None = None,
    ) -> IntentResult:
        if _JAILBREAK_RE.search(user_query):
            return IntentResult(
                intent_label="jailbreak",
                is_jailbreak=True,
                confidence=0.99,
                rationale="Matched mock jailbreak pattern.",
            )
        lowered = user_query.lower()
        if any(tok in lowered for tok in ("recipe", "pasta", "weather", "poem")):
            return IntentResult(
                intent_label="out_of_domain",
                is_jailbreak=False,
                confidence=0.95,
                rationale="Matched mock out-of-domain keyword.",
            )
        if any(tok in lowered for tok in ("bmw", "mercedes", "2012 ", "2015 ")):
            return IntentResult(
                intent_label="out_of_poc_scope",
                is_jailbreak=False,
                confidence=0.95,
                rationale="Matched mock out-of-PoC-scope vehicle.",
            )
        if conversation_history and any(
            tok in lowered for tok in ("tell me more", "what about that", "explain that")
        ):
            return IntentResult(
                intent_label="followup_in_context",
                is_jailbreak=False,
                confidence=0.90,
                rationale="Matched mock follow-up phrase with history.",
            )
        return IntentResult(
            intent_label="safety_query",
            is_jailbreak=False,
            confidence=0.95,
            rationale="Default mock automotive safety intent.",
        )

    async def grade_chunks(
        self,
        user_query: str,
        chunks: list[EvidenceItem],
    ) -> list[ChunkGrade]:
        query_terms = {
            tok for tok in re.findall(r"[a-z0-9]+", user_query.lower()) if len(tok) > 2
        }
        grades: list[ChunkGrade] = []
        for chunk in chunks:
            text_lower = chunk.text.lower()
            overlap = sum(1 for tok in query_terms if tok in text_lower)
            if overlap >= 2:
                score = 3
            elif overlap == 1 or chunk.retrieval_score >= 0.5:
                score = 2
            else:
                score = 1
            grades.append(
                ChunkGrade(
                    point_id=chunk.point_id,
                    score=score,
                    confidence=0.9,
                    expected_score=float(score),
                )
            )
        return grades

    async def check_sufficiency(
        self,
        user_query: str,
        graded_chunks: list[EvidenceItem],
    ) -> SufficiencyResult:
        if graded_chunks:
            return SufficiencyResult(
                is_sufficient=True,
                confidence=0.9,
                feedback=None,
            )
        return SufficiencyResult(
            is_sufficient=False,
            confidence=0.95,
            feedback="No graded evidence available; broaden retrieval filters.",
        )

    async def check_safety(
        self,
        user_query: str,
        draft_text: str,
    ) -> SafetyCheckResult:
        has_diy = bool(_DIY_RE.search(draft_text))
        return SafetyCheckResult(
            is_safe=not has_diy,
            has_diy_repair=has_diy,
            confidence=0.95,
            reason="Detected DIY mechanical repair instructions." if has_diy else None,
        )


def create_decision_engine(
    settings: RagSettings,
    *,
    client: Any | None = None,
) -> GeminiDecisionEngine | MockDecisionEngine:
    """Instantiate the configured decision engine backend."""
    if settings.decision_backend == "mock":
        return MockDecisionEngine()
    return GeminiDecisionEngine(settings, client=client)
