"""LangSmith observability helpers for local development tracing and feedback.

Active when ``APP_ENV=development`` and LangSmith credentials are configured in
the environment or ``.env`` file. In ``staging`` and ``production`` deployments,
LangSmith tracing is explicitly disabled in favor of Langfuse Cloud.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from rag.config import RagSettings
from rag.schemas import GuardrailReport

logger = logging.getLogger(__name__)


def _resolve_langsmith_api_key(settings: RagSettings) -> str:
    """Return the configured LangSmith API key from modern or legacy settings.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        Stripped API key string, or empty string when unset.
    """
    for candidate in (settings.langsmith_api_key, settings.langchain_api_key):
        if candidate is not None:
            raw = candidate.get_secret_value().strip()
            if raw:
                return raw
    return ""


def _resolve_langsmith_project(settings: RagSettings) -> str:
    """Return the configured LangSmith project name.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        Non-empty LangSmith project name.
    """
    if settings.langchain_project and settings.langchain_project.strip():
        return settings.langchain_project.strip()
    return (settings.langsmith_project or "autosafety-rag-dev").strip()


def is_langsmith_configured(settings: RagSettings) -> bool:
    """Return ``True`` when LangSmith tracing is enabled and an API key is set.

    Accepts both modern ``LANGSMITH_*`` and legacy ``LANGCHAIN_*`` env vars.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        Boolean indicating whether LangSmith credentials and tracing flag are set.
    """
    tracing_enabled = bool(settings.langsmith_tracing or settings.langchain_tracing_v2)
    return tracing_enabled and bool(_resolve_langsmith_api_key(settings))


def should_use_langsmith(settings: RagSettings) -> bool:
    """Return ``True`` when LangSmith should be used for the active environment.

    LangSmith is reserved for local testing (``app_env == "development"``);
    ``staging`` and ``production`` route observability to Langfuse Cloud.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        ``True`` if ``app_env == "development"`` and LangSmith is configured.
    """
    return settings.app_env == "development" and is_langsmith_configured(settings)


def configure_langsmith_env(settings: RagSettings) -> bool:
    """Synchronize process environment variables for native LangGraph LangSmith tracing.

    Because ``pydantic-settings`` loads ``.env`` into ``RagSettings`` without
    mutating ``os.environ``, this helper exports ``LANGSMITH_*`` variables into
    ``os.environ`` when running locally (``app_env == "development"``) so
    LangGraph automatically captures full node and ``Send()`` traces.

    When running in ``staging`` or ``production``, this helper explicitly forces
    ``LANGSMITH_TRACING=false`` and ``LANGCHAIN_TRACING_V2=false`` so production
    telemetry flows exclusively to Langfuse Cloud.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        ``True`` if LangSmith tracing was activated, ``False`` otherwise.
    """
    if should_use_langsmith(settings):
        api_key = _resolve_langsmith_api_key(settings)
        project = _resolve_langsmith_project(settings)
        endpoint = (settings.langsmith_endpoint or "https://api.smith.langchain.com").strip()

        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = api_key
        os.environ["LANGSMITH_ENDPOINT"] = endpoint
        os.environ["LANGSMITH_PROJECT"] = project
        logger.info("LangSmith tracing enabled for local development (project=%s).", project)
        return True

    if settings.app_env != "development":
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
    return False


def build_langsmith_client(settings: RagSettings) -> Any | None:
    """Construct a ``langsmith.Client`` when active for local development.

    Args:
        settings: Application ``RagSettings`` instance.

    Returns:
        Configured ``langsmith.Client`` instance, or ``None`` when disabled or
        initialization fails.
    """
    if not should_use_langsmith(settings):
        return None

    try:
        from langsmith import Client

        return Client(
            api_key=_resolve_langsmith_api_key(settings),
            api_url=settings.langsmith_endpoint,
        )
    except Exception as exc:
        logger.warning("Failed to initialize LangSmith client: %s", exc)
        return None


def record_langsmith_feedback(
    run_id: str,
    guardrails: GuardrailReport | None = None,
    *,
    helpful: bool | None = None,
    urgent_triggered: bool | None = None,
    comment: str | None = None,
    client: Any | None = None,
    settings: RagSettings | None = None,
) -> list[dict[str, Any]]:
    """Attach guardrail and user-feedback scores to a LangSmith run.

    Gracefully no-ops when LangSmith is inactive or unconfigured, and never
    raises on telemetry errors so API responses remain unaffected.

    Args:
        run_id: LangGraph root run UUID (matches ``turn_id``).
        guardrails: Optional ``GuardrailReport`` from a completed turn.
        helpful: Optional thumbs-up (``True``) / thumbs-down (``False``) feedback.
        urgent_triggered: Optional flag indicating an urgent recall advisory fired.
        comment: Optional free-text user feedback comment.
        client: Optional pre-built ``langsmith.Client`` (or test double).
        settings: Optional ``RagSettings`` used to construct a client if ``client``
            is ``None``.

    Returns:
        List of feedback payloads emitted (or empty list when disabled).
    """
    active_client = client
    if active_client is None and settings is not None:
        active_client = build_langsmith_client(settings)

    if active_client is None or not run_id:
        return []

    feedback_items: list[dict[str, Any]] = []
    if guardrails is not None:
        feedback_items.append(
            {
                "run_id": run_id,
                "key": "pii_redactions",
                "score": float(guardrails.pii_redactions_applied),
            }
        )
        feedback_items.append(
            {
                "run_id": run_id,
                "key": "urgent_banner_verified",
                "score": 1.0 if guardrails.urgent_banner_verified else 0.0,
            }
        )
        feedback_items.append(
            {
                "run_id": run_id,
                "key": "diy_repair_blocked",
                "score": 1.0 if guardrails.diy_repair_blocked else 0.0,
            }
        )

    if urgent_triggered is not None:
        feedback_items.append(
            {
                "run_id": run_id,
                "key": "urgent_triggered",
                "score": 1.0 if urgent_triggered else 0.0,
            }
        )

    if helpful is not None:
        payload: dict[str, Any] = {
            "run_id": run_id,
            "key": "user_helpful",
            "score": 1.0 if helpful else 0.0,
        }
        if comment:
            payload["comment"] = comment
        feedback_items.append(payload)

    recorded: list[dict[str, Any]] = []
    for item in feedback_items:
        try:
            active_client.create_feedback(**item)
            recorded.append(item)
        except Exception as exc:
            logger.warning("Failed to record LangSmith feedback %s: %s", item["key"], exc)

    return recorded
