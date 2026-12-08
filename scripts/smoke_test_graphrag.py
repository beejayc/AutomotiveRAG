"""Opt-in live GraphRAG smoke test against Neo4j AuraDB + Qdrant + LLMs.

NEVER run this script in offline CI — it makes live network calls to Neo4j
AuraDB, Qdrant Cloud, OpenRouter, and Google GenAI.

Usage:
    # Print the 5 benchmark queries without making any network calls:
    uv run python scripts/smoke_test_graphrag.py --dry-run

    # Run in-process against live .env services (Neo4j AuraDB + Qdrant + LLMs):
    uv run python scripts/smoke_test_graphrag.py

    # Or run against an already-running FastAPI server (local or Railway):
    uv run python scripts/smoke_test_graphrag.py --base-url http://localhost:8000
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from rag.api.dependencies import build_app_container, close_app_container
from rag.config import RagSettings
from rag.schemas import ChatResponse


@dataclass(frozen=True)
class BenchmarkQuery:
    """Single canonical GraphRAG benchmark test case."""

    name: str
    expected_pattern: str
    message: str


BENCHMARK_QUERIES: tuple[BenchmarkQuery, ...] = (
    BenchmarkQuery(
        name="1. Shared Powertrain",
        expected_pattern="SHARES_POWERTRAIN_WITH",
        message=(
            "Which sibling models share the same powertrain as the 2022 Hyundai "
            "Santa Fe, and do they have related recalls?"
        ),
    ),
    BenchmarkQuery(
        name="2. Investigation-to-Recall Lineage",
        expected_pattern="LED_TO",
        message=(
            "Which NHTSA ODI investigations led to safety recalls on the "
            "2022 Hyundai Santa Fe?"
        ),
    ),
    BenchmarkQuery(
        name="3. Component Defect Stats",
        expected_pattern="HAS_DEFECT_STATS",
        message=(
            "What are the most complained-about components on the 2021 Ford "
            "F-150, including crash or fire counts?"
        ),
    ),
    BenchmarkQuery(
        name="4. DTC-to-Component Bridge",
        expected_pattern="MAPS_TO_COMPONENT",
        message=(
            "What vehicle components, TSBs, and recalls are linked to OBD-II "
            "code P0300 on a 2021 Ford F-150?"
        ),
    ),
    BenchmarkQuery(
        name="5. Hybrid Qdrant + Graph",
        expected_pattern="qdrant_hybrid + knowledge_graph",
        message=(
            "Are there any engine fire recalls or related investigations on the "
            "2022 Hyundai Santa Fe and its shared-powertrain siblings?"
        ),
    ),
)


def _print_query_result(
    query: BenchmarkQuery,
    response: ChatResponse,
    elapsed_ms: float,
) -> None:
    """Print structured telemetry and plain-language summary for one query."""
    trace = response.execution_trace
    datasources = trace.datasources_queried if trace else []
    print(f"\n{'=' * 78}")
    print(f"[{query.name}] (expected: {query.expected_pattern})")
    print(f"Query:   {query.message}")
    print(f"Status:  {response.status} | Latency: {elapsed_ms:.1f} ms")
    print(f"Sources: {', '.join(datasources) if datasources else 'none'}")
    print(f"Graph Relationships ({len(response.graph_relationships)}):")
    if response.graph_relationships:
        for rel in response.graph_relationships[:6]:
            print(
                f"  - [{rel.source_label}:{rel.source_id}] "
                f"—{rel.relationship}→ [{rel.target_label}:{rel.target_id}]"
                + (f" | {rel.summary}" if rel.summary else "")
            )
        if len(response.graph_relationships) > 6:
            print(f"  ... (+{len(response.graph_relationships) - 6} more)")
    else:
        print("  (none)")
    print(f"Human Summary:\n  {response.human_summary}")


async def _run_via_http(base_url: str, timeout_seconds: float) -> int:
    """Execute the 5 benchmark queries against a running FastAPI HTTP server."""
    base = base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        health_res = await client.get(f"{base}/health")
        health_res.raise_for_status()
        health = health_res.json()
        print(f"Target Server: {base}")
        print(f"Health Check:  status={health.get('status')} checks={health.get('checks')}")
        if health.get("checks", {}).get("neo4j") != "ok":
            print(
                "WARNING: /health reports neo4j != 'ok'. Ensure ENABLE_GRAPH_RETRIEVER=true "
                "and valid Neo4j AuraDB credentials are configured.",
                file=sys.stderr,
            )

        graph_hits = 0
        for query in BENCHMARK_QUERIES:
            session_id = f"smoke-graphrag-{uuid.uuid4().hex[:8]}"
            t0 = time.perf_counter()
            res = await client.post(
                f"{base}/api/v1/chat",
                json={
                    "message": query.message,
                    "session_id": session_id,
                    "include_trace": True,
                },
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            res.raise_for_status()
            parsed = ChatResponse.model_validate(res.json())
            _print_query_result(query, parsed, elapsed_ms)
            datasources = parsed.execution_trace.datasources_queried if parsed.execution_trace else []
            if "knowledge_graph" in datasources or parsed.graph_relationships:
                graph_hits += 1

    print(f"\n{'=' * 78}")
    print(f"Smoke Test Summary: {len(BENCHMARK_QUERIES)}/5 completed, {graph_hits}/5 used Knowledge Graph.")
    return 0


async def _run_in_process() -> int:
    """Execute the 5 benchmark queries in-process against live .env services."""
    settings = RagSettings()
    if not settings.enable_graph_retriever:
        print(
            "ERROR: ENABLE_GRAPH_RETRIEVER is false. Set ENABLE_GRAPH_RETRIEVER=true "
            "in .env before running the live GraphRAG smoke test.",
            file=sys.stderr,
        )
        return 1

    container = await build_app_container(settings)
    try:
        if container.neo4j_driver is None:
            print(
                "ERROR: Neo4j driver was not initialized. Check NEO4J_URI, NEO4J_USERNAME, "
                "NEO4J_PASSWORD, and NEO4J_DATABASE in .env.",
                file=sys.stderr,
            )
            return 1

        await container.neo4j_driver.verify_connectivity()
        print(
            f"Neo4j AuraDB connectivity: OK (uri={settings.neo4j_uri}, "
            f"db={settings.neo4j_database}, password=***)"
        )

        graph_hits = 0
        for query in BENCHMARK_QUERIES:
            session_id = f"smoke-graphrag-{uuid.uuid4().hex[:8]}"
            turn_id = str(uuid.uuid4())
            graph_input: dict[str, Any] = {
                "session_id": session_id,
                "turn_id": turn_id,
                "user_query": query.message,
            }
            graph_config: dict[str, Any] = {
                "run_id": uuid.UUID(turn_id),
                "run_name": "autosafety_graphrag_smoke",
                "configurable": {"thread_id": session_id},
            }
            t0 = time.perf_counter()
            state = await container.graph.ainvoke(graph_input, config=graph_config)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            parsed = ChatResponse.model_validate(state["final_response"])
            _print_query_result(query, parsed, elapsed_ms)
            datasources = parsed.execution_trace.datasources_queried if parsed.execution_trace else []
            if "knowledge_graph" in datasources or parsed.graph_relationships:
                graph_hits += 1

        print(f"\n{'=' * 78}")
        print(f"Smoke Test Summary: {len(BENCHMARK_QUERIES)}/5 completed, {graph_hits}/5 used Knowledge Graph.")
        return 0
    finally:
        await close_app_container(container)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Opt-in live GraphRAG smoke test against Neo4j AuraDB."
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Optional running FastAPI server URL (e.g. http://localhost:8000). "
        "If omitted, runs the LangGraph pipeline in-process using .env.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=90.0,
        help="HTTP request timeout in seconds when --base-url is set (default: 90).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the 5 canonical GraphRAG benchmark queries and exit without network calls.",
    )
    return parser.parse_args()


def main() -> None:
    """CLI entrypoint for the live GraphRAG smoke test."""
    args = _parse_args()
    if args.dry_run:
        print("[DRY-RUN] Canonical GraphRAG Benchmark Queries (0 network calls):")
        for query in BENCHMARK_QUERIES:
            print(f"  - {query.name} ({query.expected_pattern}): {query.message}")
        return

    if args.base_url:
        exit_code = asyncio.run(_run_via_http(args.base_url, args.timeout))
    else:
        exit_code = asyncio.run(_run_in_process())
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
