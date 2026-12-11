"""Langfuse Cloud observability client, callback factory, and score recording helpers.

All helpers in this module degrade gracefully to no-ops when Langfuse API keys
are not configured (e.g., during local development or offline CI tests), while
providing full LangGraph trace spans and safety/helpfulness scoring in staging
and production.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from rag.config import RagSettings
from rag.schemas import GuardrailReport

logger = logging.getLogger(__name__)

_HEX_32_RE = re.compile(r"^[0-9a-f]{32}$")


def normalize_langfuse_trace_id(trace_id: str | None) -> str | None:
    """Normalize a UUID or hex string into Langfuse v3's 32-char lowercase hex trace ID.

    Langfuse v3 (OpenTelemetry-backed) requires ``trace_id`` to be exactly 32
    lowercase hexadecimal characters without hyphens. Passing a hyphenated UUID
    raises ``ValueError: invalid literal for int() with base 16`` inside
    ``CallbackHandler``.
    """
    if not trace_id:
        return None
    cleaned = trace_id.strip().replace("-", "").lower()
    if _HEX_32_RE.match(cleaned):
        return cleaned
    return None


def is_langfuse_configured(settings: RagSettings) -> bool:
    """Return ``True`` when both Langfuse public and secret keys are populated.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        Boolean indicating whether Langfuse tracing/scoring can be enabled.
    """
    public_key = (settings.langfuse_public_key or "").strip()
    secret_key = (
        settings.langfuse_secret_key.get_secret_value().strip()
        if settings.langfuse_secret_key is not None
        else ""
    )
    return bool(public_key and secret_key)


def build_langfuse_client(settings: RagSettings) -> Any | None:
    """Construct a ``Langfuse`` client when credentials are configured.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        Configured ``langfuse.Langfuse`` instance, or ``None`` if keys are unset
        or initialization fails.
    """
    if not is_langfuse_configured(settings):
        return None

    try:
        from langfuse import Langfuse

        assert settings.langfuse_secret_key is not None
        return Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            host=settings.langfuse_host,
            environment=settings.app_env,
        )
    except Exception as exc:
        logger.warning("Failed to initialize Langfuse client: %s", exc)
        return None


def build_langfuse_callback(
    settings: RagSettings,
    *,
    trace_id: str | None = None,
) -> Any | None:
    """Build a ``langfuse.langchain.CallbackHandler`` for a LangGraph invocation.

    Returns ``None`` gracefully when Langfuse keys are unset so callers can
    simply omit the callback from LangGraph's ``config["callbacks"]`` list.

    Args:
        settings: Application ``RagSettings`` instance.
        trace_id: Optional Langfuse trace identifier to associate with the run.

    Returns:
        A ``CallbackHandler`` instance when configured, otherwise ``None``.
    """
    if not is_langfuse_configured(settings):
        return None

    try:
        from langfuse.langchain import CallbackHandler

        # Ensure the Langfuse client is initialized with configured credentials.
        build_langfuse_client(settings)

        kwargs: dict[str, Any] = {"public_key": settings.langfuse_public_key}
        normalized_trace_id = normalize_langfuse_trace_id(trace_id)
        if normalized_trace_id:
            kwargs["trace_context"] = {"trace_id": normalized_trace_id}
        return CallbackHandler(**kwargs)
    except Exception as exc:
        logger.warning("Failed to build Langfuse CallbackHandler: %s", exc)
        return None


def record_langfuse_scores(
    trace_id: str,
    guardrails: GuardrailReport | None = None,
    *,
    helpful: bool | None = None,
    urgent_triggered: bool | None = None,
    comment: str | None = None,
    client: Any | None = None,
    settings: RagSettings | None = None,
) -> list[dict[str, Any]]:
    """Record guardrail and user-feedback scores on a Langfuse trace.

    Gracefully no-ops if no Langfuse client is provided and Langfuse credentials
    are not configured. Never raises on telemetry failures so user-facing API
    responses remain unaffected.

    Args:
        trace_id: Turn or trace identifier to attach scores to.
        guardrails: Optional ``GuardrailReport`` from a completed chat turn.
        helpful: Optional thumbs-up (``True``) / thumbs-down (``False``) feedback.
        urgent_triggered: Optional flag indicating an urgent recall advisory fired.
        comment: Optional free-text user feedback comment.
        client: Optional pre-built ``Langfuse`` client (or test double).
        settings: Optional ``RagSettings`` used to construct a client if ``client``
            is ``None``.

    Returns:
        List of score dictionaries emitted (or empty list when disabled).
    """
    active_client = client
    if active_client is None and settings is not None:
        active_client = build_langfuse_client(settings)

    if active_client is None or not trace_id:
        return []

    resolved_trace_id = normalize_langfuse_trace_id(trace_id) or trace_id

    scores: list[dict[str, Any]] = []
    if guardrails is not None:
        scores.append(
            {
                "trace_id": resolved_trace_id,
                "name": "pii_redactions",
                "value": float(guardrails.pii_redactions_applied),
                "data_type": "NUMERIC",
            }
        )
        scores.append(
            {
                "trace_id": resolved_trace_id,
                "name": "urgent_banner_verified",
                "value": 1.0 if guardrails.urgent_banner_verified else 0.0,
                "data_type": "BOOLEAN",
            }
        )
        scores.append(
            {
                "trace_id": resolved_trace_id,
                "name": "diy_repair_blocked",
                "value": 1.0 if guardrails.diy_repair_blocked else 0.0,
                "data_type": "BOOLEAN",
            }
        )

    if urgent_triggered is not None:
        scores.append(
            {
                "trace_id": resolved_trace_id,
                "name": "urgent_triggered",
                "value": 1.0 if urgent_triggered else 0.0,
                "data_type": "BOOLEAN",
            }
        )

    if helpful is not None:
        score_payload: dict[str, Any] = {
            "trace_id": resolved_trace_id,
            "name": "user_helpful",
            "value": 1.0 if helpful else 0.0,
            "data_type": "BOOLEAN",
        }
        if comment:
            score_payload["comment"] = comment
        scores.append(score_payload)

    recorded: list[dict[str, Any]] = []
    for item in scores:
        try:
            active_client.create_score(**item)
            recorded.append(item)
        except Exception as exc:
            logger.warning("Failed to record Langfuse score %s: %s", item["name"], exc)

    return recorded
