"""FastAPI HTTP and SSE routes for the AutoSafety Intelligence RAG backend.

Exposes all 8 endpoints specified in ``System Design (RAG).md`` (§8):
- ``POST /api/v1/chat`` — Synchronous chat turn returning validated ``ChatResponse``.
- ``POST /api/v1/chat/stream`` — SSE stream emitting ``event: status`` per node
  and ``event: final`` only after ``response_validator`` + ``persist_state``.
- ``GET /api/v1/sessions/{session_id}`` — Inspect checkpointed session history.
- ``DELETE /api/v1/sessions/{session_id}`` — Clear a session's checkpointed state.
- ``POST /api/v1/feedback`` — Record user helpfulness rating (Postgres + Langfuse).
- ``POST /api/v1/metrics/citation-click`` — Track official citation click-throughs.
- ``GET /api/v1/metrics/summary`` — Admin-authenticated KPI summary for ``/admin``.
- ``GET /health`` — Readiness probe reporting ``qdrant``, ``postgres``, ``presidio``, and ``neo4j``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from rag.api.dependencies import AppContainer, get_container, verify_admin_token
from rag.observability.langfuse_client import (
    build_langfuse_callback,
    record_langfuse_scores,
)
from rag.observability.langsmith_client import record_langsmith_feedback
from rag.observability.usage_repo import usage_event_from_chat_response
from rag.retrieval.vehicle_compare import VehicleSafetyComparer
from rag.schemas import (
    ChatRequest,
    ChatResponse,
    CitationClickRequest,
    FeedbackRequest,
    MetricsSummaryResponse,
    VehicleCatalogResponse,
    VehicleCompareRequest,
    VehicleCompareResponse,
)

logger = logging.getLogger(__name__)

limiter = Limiter(key_func=get_remote_address)
router = APIRouter()

NODE_STATUS_LABELS: dict[str, str] = {
    "load_state": "Loading conversation state",
    "intent_understand": "Understanding intent & safety scope",
    "safe_refusal": "Applying safety scope refusal",
    "direct_answer": "Answering follow-up from verified context",
    "query_planner": "Planning targeted safety queries",
    "retrieve_worker": "Retrieving NHTSA & vehicle records",
    "merge_context": "Merging evidence & checking urgent recalls",
    "context_grader": "Grading evidence relevance",
    "response_drafter": "Drafting plain-language safety summary",
    "response_validator": "Running PII scrubbing & safety guardrails",
    "persist_state": "Finalizing response",
}


def _format_sse_event(event_name: str, payload: dict[str, Any]) -> str:
    """Serialize a Server-Sent Event frame with ``event:`` and JSON ``data:``.

    Args:
        event_name: SSE event type (e.g., ``"status"``, ``"final"``, ``"error"``).
        payload: JSON-serializable event payload dictionary.

    Returns:
        Formatted SSE frame terminated by a blank line (``\\n\\n``).
    """
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


def _prepare_graph_invocation(
    payload: ChatRequest,
    container: AppContainer,
) -> tuple[dict[str, Any], dict[str, Any], str, str]:
    """Build LangGraph input state and runnable config for a chat turn.

    Args:
        payload: Validated inbound ``ChatRequest``.
        container: Active ``AppContainer``.

    Returns:
        Tuple of ``(graph_input, graph_config, session_id, turn_id)``.
    """
    session_id = (payload.session_id or "").strip() or str(uuid.uuid4())
    turn_id = str(uuid.uuid4())

    user_query = payload.message.strip()
    if payload.vin and payload.vin.strip():
        vin = payload.vin.strip().upper()
        if vin not in user_query.upper():
            user_query = f"{user_query} (VIN: {vin})"

    graph_input: dict[str, Any] = {
        "session_id": session_id,
        "turn_id": turn_id,
        "user_query": user_query,
    }

    graph_config: dict[str, Any] = {
        "run_id": uuid.UUID(turn_id),
        "run_name": "autosafety_rag_turn",
        "configurable": {"thread_id": session_id},
        "metadata": {
            "session_id": session_id,
            "turn_id": turn_id,
            "app_env": container.settings.app_env,
        },
    }

    # LangSmith handles local dev automatically via env vars; Langfuse handles staging/prod
    if container.settings.app_env != "development":
        callback = build_langfuse_callback(container.settings, trace_id=turn_id)
        if callback is not None:
            graph_config["callbacks"] = [callback]

    return graph_input, graph_config, session_id, turn_id


async def _record_turn_telemetry(
    chat_response: ChatResponse,
    container: AppContainer,
) -> None:
    """Persist non-PII ``UsageEvent`` and emit observability guardrail scores.

    Routes scores to LangSmith in local development and Langfuse in staging /
    production. Telemetry errors are logged as warnings and never fail the HTTP
    response.

    Args:
        chat_response: Finalized, PII-scrubbed ``ChatResponse``.
        container: Active ``AppContainer``.
    """
    try:
        event = usage_event_from_chat_response(chat_response)
        await container.usage_repo.log_event(event)
    except Exception as exc:
        logger.warning("Failed to log usage_event for turn_id=%s: %s", chat_response.turn_id, exc)

    record_langsmith_feedback(
        run_id=chat_response.turn_id,
        guardrails=chat_response.guardrails,
        urgent_triggered=bool(chat_response.urgent_advisories),
        client=container.langsmith_client,
    )

    record_langfuse_scores(
        trace_id=chat_response.turn_id,
        guardrails=chat_response.guardrails,
        urgent_triggered=bool(chat_response.urgent_advisories),
        client=container.langfuse_client,
    )


def _apply_trace_preference(
    chat_response: ChatResponse,
    include_trace: bool | None,
) -> ChatResponse:
    """Strip ``execution_trace`` when the caller explicitly sets ``include_trace=False``.

    Args:
        chat_response: Validated ``ChatResponse``.
        include_trace: Optional caller override from ``ChatRequest.include_trace``.

    Returns:
        Original or trace-omitted ``ChatResponse``.
    """
    if include_trace is False:
        return chat_response.model_copy(update={"execution_trace": None})
    return chat_response


@router.post("/api/v1/chat", response_model=ChatResponse)
@limiter.limit("30/minute")
async def chat_endpoint(
    request: Request,
    payload: ChatRequest,
    container: AppContainer = Depends(get_container),
) -> ChatResponse:
    """Execute one synchronous conversational safety turn through LangGraph.

    Args:
        request: Incoming FastAPI ``Request`` (required by ``slowapi`` limiter).
        payload: Validated ``ChatRequest`` containing user message and optional
            ``session_id`` / ``vin``.
        container: Active ``AppContainer``.

    Returns:
        Validated ``ChatResponse`` leading with ``human_summary``.
    """
    graph_input, graph_config, _, _ = _prepare_graph_invocation(payload, container)
    state = await container.graph.ainvoke(graph_input, config=graph_config)

    final_raw = state.get("final_response")
    if not final_raw:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Graph execution completed without producing a final response.",
        )

    chat_response = ChatResponse.model_validate(final_raw)
    await _record_turn_telemetry(chat_response, container)
    return _apply_trace_preference(chat_response, payload.include_trace)


@router.post("/api/v1/chat/stream")
@limiter.limit("30/minute")
async def chat_stream_endpoint(
    request: Request,
    payload: ChatRequest,
    container: AppContainer = Depends(get_container),
) -> StreamingResponse:
    """Stream node-level progress via SSE, emitting ``final`` only after validation.

    Guarantees that unredacted draft tokens are never streamed to the client:
    ``event: status`` carries only node progress metadata, and ``event: final``
    carries the validated, Presidio-scrubbed ``ChatResponse`` emitted by
    ``persist_state``.

    Args:
        request: Incoming FastAPI ``Request`` (required by ``slowapi`` limiter).
        payload: Validated ``ChatRequest``.
        container: Active ``AppContainer``.

    Returns:
        ``StreamingResponse`` with ``media_type="text/event-stream"``.
    """
    graph_input, graph_config, session_id, turn_id = _prepare_graph_invocation(
        payload, container
    )

    async def event_generator() -> AsyncIterator[str]:
        """Yield SSE ``status`` events per node transition followed by ``final``."""
        final_raw: dict[str, Any] | None = None
        try:
            async for chunk in container.graph.astream(
                graph_input,
                config=graph_config,
                stream_mode="updates",
            ):
                if not isinstance(chunk, dict):
                    continue
                for node_name, node_update in chunk.items():
                    yield _format_sse_event(
                        "status",
                        {
                            "node": node_name,
                            "stage": NODE_STATUS_LABELS.get(node_name, node_name),
                            "session_id": session_id,
                            "turn_id": turn_id,
                        },
                    )
                    if (
                        node_name == "persist_state"
                        and isinstance(node_update, dict)
                        and node_update.get("final_response")
                    ):
                        final_raw = node_update["final_response"]

            if final_raw is None:
                yield _format_sse_event(
                    "error",
                    {"detail": "Graph completed without producing a final response."},
                )
                return

            chat_response = ChatResponse.model_validate(final_raw)
            await _record_turn_telemetry(chat_response, container)
            output_response = _apply_trace_preference(
                chat_response, payload.include_trace
            )
            yield _format_sse_event("final", output_response.model_dump())
        except Exception as exc:
            logger.exception("Error during SSE chat stream for turn_id=%s", turn_id)
            yield _format_sse_event("error", {"detail": str(exc)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/v1/sessions/{session_id}")
async def get_session_endpoint(
    session_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Fetch checkpointed conversation history and active vehicle for a session.

    Args:
        session_id: Conversation session identifier.
        container: Active ``AppContainer``.

    Returns:
        Dictionary containing ``session_id``, ``messages``, and ``active_vehicle``.

    Raises:
        HTTPException: ``404`` if no checkpointed state exists for ``session_id``.
    """
    snapshot = await container.graph.aget_state(
        {"configurable": {"thread_id": session_id}}
    )
    values = dict(snapshot.values or {}) if snapshot is not None else {}
    messages = list(values.get("messages") or [])
    active_vehicle = values.get("active_vehicle")

    if not messages and active_vehicle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id!r} not found.",
        )

    return {
        "session_id": session_id,
        "messages": messages,
        "active_vehicle": active_vehicle,
    }


@router.delete("/api/v1/sessions/{session_id}")
async def delete_session_endpoint(
    session_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Clear checkpointed conversation history and vehicle state for a session.

    Args:
        session_id: Conversation session identifier to delete.
        container: Active ``AppContainer``.

    Returns:
        Confirmation dictionary ``{"session_id": ..., "deleted": True}``.
    """
    checkpointer = container.checkpointer
    adelete_thread = getattr(checkpointer, "adelete_thread", None)
    delete_thread = getattr(checkpointer, "delete_thread", None)

    if callable(adelete_thread):
        await adelete_thread(session_id)
    elif callable(delete_thread):
        await asyncio.to_thread(delete_thread, session_id)
    else:
        await container.graph.aupdate_state(
            {"configurable": {"thread_id": session_id}},
            {"messages": [], "active_vehicle": None, "graded_context": [], "urgent_advisories": []},
        )

    return {"session_id": session_id, "deleted": True}


@router.post("/api/v1/feedback")
async def feedback_endpoint(
    payload: FeedbackRequest,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Record user helpfulness feedback into Postgres ``usage_events`` and Langfuse.

    Args:
        payload: Validated ``FeedbackRequest`` containing ``turn_id``, ``helpful``,
            and optional ``comment``.
        container: Active ``AppContainer``.

    Returns:
        Confirmation dictionary with ``status``, ``turn_id``, and ``found``.
    """
    found = await container.usage_repo.record_feedback(
        payload.turn_id, payload.helpful
    )
    record_langsmith_feedback(
        run_id=payload.turn_id,
        helpful=payload.helpful,
        comment=payload.comment,
        client=container.langsmith_client,
    )
    record_langfuse_scores(
        trace_id=payload.turn_id,
        helpful=payload.helpful,
        comment=payload.comment,
        client=container.langfuse_client,
    )
    return {
        "status": "recorded",
        "turn_id": payload.turn_id,
        "found": found,
    }


@router.post("/api/v1/metrics/citation-click")
async def citation_click_endpoint(
    payload: CitationClickRequest,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Increment the citation click counter for a completed turn (PRD §7.1 KPI).

    Args:
        payload: Validated ``CitationClickRequest``.
        container: Active ``AppContainer``.

    Returns:
        Confirmation dictionary with ``status``, ``turn_id``, and ``found``.
    """
    found = await container.usage_repo.increment_citation_click(payload.turn_id)
    return {
        "status": "recorded",
        "turn_id": payload.turn_id,
        "found": found,
    }


@router.get(
    "/api/v1/metrics/summary",
    response_model=MetricsSummaryResponse,
    dependencies=[Depends(verify_admin_token)],
)
async def metrics_summary_endpoint(
    days: int = Query(default=7, ge=1, le=365),
    container: AppContainer = Depends(get_container),
) -> MetricsSummaryResponse:
    """Return aggregated non-PII usage & safety compliance metrics for ``/admin``.

    Protected by ``Authorization: Bearer <ADMIN_METRICS_TOKEN>``.

    Args:
        days: Trailing lookback window in days (default ``7``).
        container: Active ``AppContainer``.

    Returns:
        Aggregated ``MetricsSummaryResponse``.
    """
    return await container.usage_repo.get_metrics_summary(days=days)


def _get_vehicle_comparer(container: AppContainer) -> VehicleSafetyComparer:
    """Build a ``VehicleSafetyComparer`` bound to the container's Neo4j driver."""
    if container.neo4j_driver is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Knowledge Graph (Neo4j) is not configured or disabled on this server. "
                "Enable ENABLE_GRAPH_RETRIEVER and set NEO4J_URI / NEO4J_PASSWORD to use "
                "Side-by-Side Vehicle Comparison."
            ),
        )
    return VehicleSafetyComparer(
        driver=container.neo4j_driver,
        database=container.settings.neo4j_database,
        timeout_seconds=max(container.settings.graph_query_timeout_seconds, 8.0),
        data_as_of=container.settings.data_as_of,
        ncap_client=container.ncap_client,
    )


@router.get("/api/v1/vehicles", response_model=VehicleCatalogResponse)
async def list_vehicles_endpoint(
    make: str = Query(default="", max_length=60),
    year: int = Query(default=0, ge=0, le=2026),
    q: str = Query(default="", max_length=80),
    limit: int = Query(default=500, ge=1, le=2000),
    container: AppContainer = Depends(get_container),
) -> VehicleCatalogResponse:
    """List vehicles available in the Neo4j Knowledge Graph for comparison selectors."""
    comparer = _get_vehicle_comparer(container)
    try:
        return await comparer.list_vehicles(
            make=make,
            year=year,
            query=q,
            limit=limit,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Failed to list vehicles from Neo4j: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to query vehicle catalog from Neo4j.",
        ) from exc


@router.post("/api/v1/compare", response_model=VehicleCompareResponse)
@limiter.limit("30/minute")
async def compare_vehicles_endpoint(
    request: Request,
    payload: VehicleCompareRequest,
    container: AppContainer = Depends(get_container),
) -> VehicleCompareResponse:
    """Compare 2–3 vehicles side-by-side using Neo4j Knowledge Graph safety data."""
    comparer = _get_vehicle_comparer(container)
    try:
        return await comparer.compare_vehicles(payload.vehicles)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Vehicle safety comparison failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to complete side-by-side safety comparison from Neo4j.",
        ) from exc


@router.get("/health")
async def health_endpoint(
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Readiness probe reporting live status of ``qdrant``, ``postgres``, ``presidio``, and ``neo4j``.

    Args:
        container: Active ``AppContainer``.

    Returns:
        Health report dictionary with top-level ``status`` (``"ok"`` or
        ``"degraded"``) and individual component statuses under ``checks``.
    """
    presidio_ok = bool(container.pii_scrubber.is_loaded)
    postgres_ok = await container.usage_repo.ping()

    qdrant_status = "not_configured"
    qdrant_ok = True
    if container.qdrant_client is not None:
        try:
            await asyncio.to_thread(container.qdrant_client.get_collections)
            qdrant_status = "ok"
            qdrant_ok = True
        except Exception as exc:
            logger.warning("Qdrant health check failed: %s", exc)
            qdrant_status = "error"
            qdrant_ok = False

    neo4j_status = "disabled"
    neo4j_ok = True
    if container.settings.enable_graph_retriever:
        if container.neo4j_driver is None:
            neo4j_status = "degraded"
            neo4j_ok = False
        else:
            try:
                verify_fn = container.neo4j_driver.verify_connectivity
                res = verify_fn()
                if hasattr(res, "__await__"):
                    await res
                neo4j_status = "ok"
                neo4j_ok = True
            except Exception as exc:
                logger.warning("Neo4j health check failed: %s", exc)
                neo4j_status = "degraded"
                neo4j_ok = False

    overall_ok = presidio_ok and postgres_ok and qdrant_ok and neo4j_ok
    return {
        "status": "ok" if overall_ok else "degraded",
        "checks": {
            "qdrant": qdrant_status,
            "postgres": "ok" if postgres_ok else "error",
            "presidio": "ok" if presidio_ok else "error",
            "neo4j": neo4j_status,
        },
    }
