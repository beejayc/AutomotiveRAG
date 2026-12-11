"""FastAPI lifespan dependency container and authentication helpers.

Wires all runtime components for the AutoSafety Intelligence API:
- LangGraph checkpointer (``AsyncPostgresSaver`` when ``DATABASE_URL`` is set,
  otherwise ``MemorySaver`` for local development and tests).
- Retrieval registry (``QdrantHybridRetriever`` + ``VPICVinRetriever``).
- Guardrails (``PresidioPIIScrubber`` + ``ResponseGuardrailPipeline``).
- Hybrid LLM clients (OpenRouter tiers + ``gemini-decision-1`` engine).
- Observability (``Langfuse`` client + ``PostgresUsageRepo`` / ``InMemoryUsageRepo``).
"""

from __future__ import annotations

import asyncio
import hmac
import logging
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.state import CompiledStateGraph

from rag.config import RagSettings
from rag.graph.builder import build_rag_graph
from rag.graph.nodes import GraphDependencies
from rag.guardrails.pii_scrubber import PresidioPIIScrubber
from rag.guardrails.safety_validator import ResponseGuardrailPipeline
from rag.llm.factory import create_decision_engine
from rag.llm.openrouter_client import build_openrouter_llm
from rag.observability.langfuse_client import build_langfuse_client
from rag.observability.langsmith_client import (
    build_langsmith_client,
    configure_langsmith_env,
)
from rag.observability.usage_repo import (
    InMemoryUsageRepo,
    PostgresUsageRepo,
    UsageRepo,
)
from rag.retrieval.base import RetrieverRegistry
from rag.retrieval.knowledge_graph import Neo4jGraphRetriever
from rag.retrieval.nhtsa_ncap import NhtsaNcapClient
from rag.retrieval.qdrant_hybrid import QdrantHybridRetriever
from rag.retrieval.vpic_vin import VPICVinRetriever

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AppContainer:
    """Runtime container holding all wired singletons attached to ``app.state``.

    Attributes:
        settings: Active ``RagSettings`` configuration.
        graph: Compiled 9-stage LangGraph ``CompiledStateGraph``.
        checkpointer: Active LangGraph checkpointer (Postgres or Memory).
        usage_repo: Active non-PII analytics repository (Postgres or InMemory).
        pii_scrubber: Loaded Microsoft Presidio PII scrubber instance.
        qdrant_client: Optional ``QdrantClient`` used for ``/health`` probes.
        langfuse_client: Optional ``Langfuse`` client for production trace scoring.
        langsmith_client: Optional ``langsmith.Client`` for local dev feedback.
        postgres_cm: Optional async context manager owning the Postgres
            checkpointer connection pool for clean shutdown.
    """

    settings: RagSettings
    graph: CompiledStateGraph
    checkpointer: BaseCheckpointSaver
    usage_repo: UsageRepo
    pii_scrubber: PresidioPIIScrubber
    qdrant_client: Any | None = None
    neo4j_driver: Any | None = None
    ncap_client: Any | None = None
    langfuse_client: Any | None = None
    langsmith_client: Any | None = None
    postgres_cm: Any | None = None


async def build_app_container(settings: RagSettings) -> AppContainer:
    """Construct and initialize the full runtime ``AppContainer`` at startup.

    Validates production secrets up front, initializes PostgreSQL checkpointer
    and ``usage_events`` schema when ``DATABASE_URL`` is configured (or falls
    back cleanly to in-memory stores in development/tests), and compiles the
    LangGraph state machine.

    Args:
        settings: Application ``RagSettings`` loaded from environment.

    Returns:
        Fully initialized ``AppContainer`` ready to serve FastAPI requests.
    """
    settings.validate_production_secrets()

    postgres_cm: Any | None = None
    checkpointer: BaseCheckpointSaver
    usage_repo: UsageRepo

    db_url = (
        settings.database_url.get_secret_value().strip()
        if settings.database_url is not None
        else ""
    )
    if db_url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        postgres_cm = AsyncPostgresSaver.from_conn_string(db_url)
        checkpointer = await postgres_cm.__aenter__()
        await checkpointer.setup()

        usage_repo = PostgresUsageRepo(db_url)
        await usage_repo.init_schema()
        logger.info("Initialized PostgreSQL checkpointer and usage_events schema.")
    else:
        checkpointer = MemorySaver()
        usage_repo = InMemoryUsageRepo()
        await usage_repo.init_schema()
        logger.info("DATABASE_URL unset; using MemorySaver and InMemoryUsageRepo.")

    # Generative OpenRouter LLMs (only built if key is configured)
    planner_llm: Any = None
    drafter_llm: Any = None
    fast_llm: Any = None
    if settings.openrouter_api_key and settings.openrouter_api_key.get_secret_value().strip():
        planner_llm = build_openrouter_llm(settings, "planner")
        drafter_llm = build_openrouter_llm(settings, "drafter")
        fast_llm = build_openrouter_llm(settings, "fast")

    # Retrieval registry: Qdrant Hybrid + NHTSA vPIC VIN + optional Neo4j Graph (Phase 2)
    registry = RetrieverRegistry()
    qdrant_client: Any | None = None
    if settings.qdrant_url and settings.qdrant_url.strip():
        from qdrant_client import QdrantClient

        qdrant_api_key = (
            settings.qdrant_api_key.get_secret_value()
            if settings.qdrant_api_key is not None
            else None
        )
        qdrant_client = QdrantClient(
            url=settings.qdrant_url.strip(),
            api_key=qdrant_api_key,
        )
        qdrant_retriever = QdrantHybridRetriever(
            client=qdrant_client,
            collection_name=settings.qdrant_collection,
        )
        registry.register(qdrant_retriever)
        # Pre-load FastEmbed dense + sparse ONNX models once at startup so
        # concurrent first-request sub-queries never race on model initialization.
        try:
            await asyncio.to_thread(qdrant_retriever.warmup)
            logger.info("Pre-warmed FastEmbed dense + sparse query models.")
        except Exception as exc:
            logger.warning("FastEmbed warmup skipped (will load on first query): %s", exc)
    registry.register(VPICVinRetriever())

    neo4j_driver: Any | None = None
    if settings.enable_graph_retriever and settings.neo4j_uri and settings.neo4j_uri.strip():
        from neo4j import AsyncGraphDatabase

        neo4j_password = (
            settings.neo4j_password.get_secret_value()
            if settings.neo4j_password is not None
            else ""
        )
        neo4j_driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri.strip(),
            auth=(settings.neo4j_username, neo4j_password),
        )
        registry.register(
            Neo4jGraphRetriever(
                driver=neo4j_driver,
                database=settings.neo4j_database,
                fast_llm=fast_llm,
                enable_text_to_cypher=settings.enable_graph_text_to_cypher,
                max_results=settings.graph_max_results,
                timeout_seconds=settings.graph_query_timeout_seconds,
            )
        )
        logger.info("Initialized Neo4jGraphRetriever (database=%s).", settings.neo4j_database)

    # Decision engine & guardrails
    decision_engine = create_decision_engine(settings)
    pii_scrubber = PresidioPIIScrubber()
    guardrail_pipeline = ResponseGuardrailPipeline(
        pii_scrubber=pii_scrubber,
        safety_checker=decision_engine,
    )

    graph_deps = GraphDependencies(
        settings=settings,
        intent_classifier=decision_engine,
        context_grader=decision_engine,
        retriever_registry=registry,
        guardrail_pipeline=guardrail_pipeline,
        planner_llm=planner_llm,
        drafter_llm=drafter_llm,
        fast_llm=fast_llm,
    )
    graph = build_rag_graph(graph_deps, checkpointer=checkpointer)

    # Observability routing: LangSmith for local development, Langfuse for staging/production
    configure_langsmith_env(settings)
    langsmith_client: Any | None = None
    langfuse_client: Any | None = None
    if settings.app_env == "development":
        langsmith_client = build_langsmith_client(settings)
    else:
        langfuse_client = build_langfuse_client(settings)

    return AppContainer(
        settings=settings,
        graph=graph,
        checkpointer=checkpointer,
        usage_repo=usage_repo,
        pii_scrubber=pii_scrubber,
        qdrant_client=qdrant_client,
        neo4j_driver=neo4j_driver,
        ncap_client=NhtsaNcapClient(),
        langfuse_client=langfuse_client,
        langsmith_client=langsmith_client,
        postgres_cm=postgres_cm,
    )


async def close_app_container(container: AppContainer) -> None:
    """Gracefully release all open resources held by ``container`` on shutdown.

    Args:
        container: Active ``AppContainer`` created during app lifespan startup.
    """
    await container.usage_repo.close()

    if container.postgres_cm is not None:
        try:
            await container.postgres_cm.__aexit__(None, None, None)
        except Exception as exc:
            logger.warning("Error closing AsyncPostgresSaver: %s", exc)

    if container.qdrant_client is not None:
        close_fn = getattr(container.qdrant_client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as exc:
                logger.warning("Error closing QdrantClient: %s", exc)

    if container.neo4j_driver is not None:
        close_fn = getattr(container.neo4j_driver, "close", None)
        if callable(close_fn):
            try:
                res = close_fn()
                if hasattr(res, "__await__"):
                    await res
            except Exception as exc:
                logger.warning("Error closing Neo4j driver: %s", exc)

    if container.langfuse_client is not None:
        flush_fn = getattr(container.langfuse_client, "flush", None)
        if callable(flush_fn):
            try:
                flush_fn()
            except Exception as exc:
                logger.warning("Error flushing Langfuse client: %s", exc)


def get_container(request: Request) -> AppContainer:
    """FastAPI dependency returning the active ``AppContainer`` from ``app.state``.

    Args:
        request: Incoming FastAPI ``Request``.

    Returns:
        The initialized ``AppContainer``.

    Raises:
        HTTPException: ``503`` if the application container is not initialized.
    """
    container: AppContainer | None = getattr(request.app.state, "container", None)
    if container is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Application dependencies are not initialized.",
        )
    return container


def verify_admin_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    container: AppContainer = Depends(get_container),
) -> None:
    """FastAPI dependency enforcing ``Authorization: Bearer <ADMIN_METRICS_TOKEN>``.

    Uses constant-time comparison (``hmac.compare_digest``) to protect
    ``GET /api/v1/metrics/summary`` from unauthorized access.

    Args:
        credentials: Parsed HTTP Bearer credentials from the ``Authorization`` header.
        container: Active ``AppContainer`` providing ``settings.admin_metrics_token``.

    Raises:
        HTTPException: ``401 Unauthorized`` if the bearer token is missing or invalid,
            or ``503 Service Unavailable`` if ``ADMIN_METRICS_TOKEN`` is unconfigured.
    """
    expected_secret = container.settings.admin_metrics_token
    expected_token = (
        expected_secret.get_secret_value().strip()
        if expected_secret is not None
        else ""
    )
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_METRICS_TOKEN is not configured on the server.",
        )

    if credentials is None or not hmac.compare_digest(
        credentials.credentials, expected_token
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing admin bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
