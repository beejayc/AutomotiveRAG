"""Hybrid LLM and calibrated decision client layer for AutoSafety Intelligence."""

from rag.llm.factory import MockDecisionEngine, create_decision_engine
from rag.llm.gemini_decision import DecisionEngineError, GeminiDecisionEngine
from rag.llm.openrouter_client import (
    LLMInvocationError,
    ModelTier,
    ainvoke_structured,
    build_openrouter_llm,
    invoke_structured,
    resolve_openrouter_model,
)
from rag.llm.protocols import (
    ChunkGrade,
    ContextGrader,
    IntentClassifier,
    IntentResult,
    SafetyCheckResult,
    SafetyDecisionChecker,
    SufficiencyResult,
)

__all__ = [
    "ChunkGrade",
    "ContextGrader",
    "DecisionEngineError",
    "GeminiDecisionEngine",
    "IntentClassifier",
    "IntentResult",
    "LLMInvocationError",
    "MockDecisionEngine",
    "ModelTier",
    "SafetyCheckResult",
    "SafetyDecisionChecker",
    "SufficiencyResult",
    "ainvoke_structured",
    "build_openrouter_llm",
    "create_decision_engine",
    "invoke_structured",
    "resolve_openrouter_model",
]
