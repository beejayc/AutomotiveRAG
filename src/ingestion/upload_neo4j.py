"""Sprint 9: Idempotent Neo4j AuraDB Bulk Loader & Schema Constraint Applicator.

Loads the 7 Gold Knowledge Graph node Parquet tables and 11 edge Parquet tables
from ``data/gold/graph/`` into Neo4j AuraDB using:
1. Idempotent ``CREATE CONSTRAINT ... IF NOT EXISTS`` and ``CREATE INDEX ... IF NOT EXISTS``
2. Batched ``UNWIND $rows AS row MERGE ... SET ...`` writes (all nodes before any edge)
3. Retry/backoff on transient AuraDB errors
4. Live count parity verification against ``graph_build_summary.json``

CLI usage:
    uv run python -m ingestion.upload_neo4j --dry-run
    uv run python -m ingestion.upload_neo4j --batch-size 1000
    uv run python -m ingestion.upload_neo4j --verify-only
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path
from typing import Any, Iterator

import pyarrow.parquet as pq
from dotenv import load_dotenv
from neo4j import GraphDatabase
from neo4j.exceptions import (
    Neo4jError,
    ServiceUnavailable,
    SessionExpired,
    TransientError,
)

from ingestion.build_graph_gold import DEFAULT_GRAPH_GOLD_DIR
from ingestion.graph_schema import ALL_GRAPH_TABLE_SCHEMAS
from ingestion.neo4j_schema import (
    ALL_LOAD_SPECS,
    CONSTRAINTS_AND_INDEXES,
    EDGE_LOAD_SPECS,
    NODE_LOAD_SPECS,
    LoadSpec,
)

_TRANSIENT_EXCEPTIONS = (TransientError, ServiceUnavailable, SessionExpired, OSError)


def mask_secret(value: str | None) -> str:
    """Mask sensitive credentials so passwords never appear in logs or summaries."""
    if not value:
        return "<unset>"
    return "***"


def iter_parquet_batches(
    parquet_path: Path | str,
    *,
    batch_size: int = 1000,
) -> Iterator[list[dict[str, Any]]]:
    """Stream a Parquet file in Python-dict batches of at most ``batch_size`` rows."""
    if batch_size < 1:
        raise ValueError(f"batch_size must be >= 1, got {batch_size}")
    pf = pq.ParquetFile(parquet_path)
    for record_batch in pf.iter_batches(batch_size=batch_size):
        rows = record_batch.to_pylist()
        if rows:
            yield rows


def validate_graph_parquet_dir(graph_dir: Path | str) -> dict[str, int]:
    """Validate that all 18 Gold Graph Parquet files exist and match PyArrow schemas.

    Returns ``{table_name: row_count}``.
    """
    base = Path(graph_dir)
    if not base.is_dir():
        raise FileNotFoundError(f"Graph Gold directory not found: {base}")

    counts: dict[str, int] = {}
    for spec in ALL_LOAD_SPECS:
        pq_path = base / spec.filename
        if not pq_path.is_file():
            raise FileNotFoundError(f"Missing required Gold Graph Parquet file: {pq_path}")
        pf = pq.ParquetFile(pq_path)
        expected_schema = ALL_GRAPH_TABLE_SCHEMAS[spec.table_name]
        actual_schema = pf.schema_arrow
        if not actual_schema.equals(expected_schema):
            raise ValueError(
                f"Schema mismatch in {pq_path}: expected {expected_schema}, got {actual_schema}"
            )
        counts[spec.table_name] = pf.metadata.num_rows
    return counts


def _run_with_retry(
    fn: Any,
    *,
    max_retries: int = 3,
    base_backoff_seconds: float = 1.0,
) -> Any:
    """Execute ``fn()`` with exponential backoff on transient Neo4j errors."""
    attempt = 0
    while True:
        try:
            return fn()
        except _TRANSIENT_EXCEPTIONS:
            attempt += 1
            if attempt > max_retries:
                raise
            sleep_for = base_backoff_seconds * (2 ** (attempt - 1))
            time.sleep(sleep_for)
        except Neo4jError as exc:
            # Retry transient Neo4j error codes if surfaced via generic Neo4jError
            if exc.is_retryable() and attempt < max_retries:
                attempt += 1
                sleep_for = base_backoff_seconds * (2 ** (attempt - 1))
                time.sleep(sleep_for)
                continue
            raise


def apply_constraints_and_indexes(
    session: Any,
    *,
    max_retries: int = 3,
    base_backoff_seconds: float = 1.0,
) -> int:
    """Apply all 7 UNIQUE constraints and 4 secondary indexes before data load."""
    applied = 0
    for ddl in CONSTRAINTS_AND_INDEXES:

        def _exec_ddl(stmt: str = ddl) -> None:
            result = session.run(stmt)
            if hasattr(result, "consume"):
                result.consume()

        _run_with_retry(
            _exec_ddl,
            max_retries=max_retries,
            base_backoff_seconds=base_backoff_seconds,
        )
        applied += 1
    return applied


def load_table_batches(
    session: Any,
    spec: LoadSpec,
    parquet_path: Path | str,
    *,
    batch_size: int = 1000,
    max_retries: int = 3,
    base_backoff_seconds: float = 1.0,
) -> tuple[int, int]:
    """Load a single Gold Graph Parquet table into Neo4j in idempotent batches.

    Returns ``(rows_loaded, batches_executed)``.
    """
    rows_loaded = 0
    batches_executed = 0

    for batch in iter_parquet_batches(parquet_path, batch_size=batch_size):

        def _write_batch(tx: Any, rows: list[dict[str, Any]] = batch) -> None:
            res = tx.run(spec.cypher, rows=rows)
            if hasattr(res, "consume"):
                res.consume()

        def _exec() -> None:
            if hasattr(session, "execute_write"):
                session.execute_write(_write_batch)
            else:
                res = session.run(spec.cypher, rows=batch)
                if hasattr(res, "consume"):
                    res.consume()

        _run_with_retry(
            _exec,
            max_retries=max_retries,
            base_backoff_seconds=base_backoff_seconds,
        )
        rows_loaded += len(batch)
        batches_executed += 1

    return rows_loaded, batches_executed


def _load_expected_counts(graph_dir: Path) -> tuple[dict[str, int], dict[str, int]]:
    """Read expected node/edge counts from ``graph_build_summary.json`` or Parquet metadata."""
    summary_path = graph_dir / "graph_build_summary.json"
    if summary_path.is_file():
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        node_counts = data.get("node_counts", {})
        edge_counts = data.get("edge_counts", {})
        if node_counts and edge_counts:
            return (
                {k: int(v) for k, v in node_counts.items()},
                {k: int(v) for k, v in edge_counts.items()},
            )

    all_counts = validate_graph_parquet_dir(graph_dir)
    expected_nodes = {s.table_name: all_counts[s.table_name] for s in NODE_LOAD_SPECS}
    expected_edges = {s.table_name: all_counts[s.table_name] for s in EDGE_LOAD_SPECS}
    return expected_nodes, expected_edges


def verify_neo4j_counts(
    session: Any,
    graph_dir: Path | str,
) -> dict[str, Any]:
    """Query live Neo4j counts by label/type and compare against expected Gold counts."""
    base = Path(graph_dir)
    expected_nodes, expected_edges = _load_expected_counts(base)

    live_nodes: dict[str, int] = {}
    live_edges: dict[str, int] = {}
    mismatches: list[dict[str, Any]] = []

    for spec in NODE_LOAD_SPECS:
        cypher = f"MATCH (n:{spec.neo4j_name}) RETURN count(n) AS cnt"
        record = session.run(cypher).single()
        actual = int(record["cnt"]) if record is not None else 0
        live_nodes[spec.neo4j_name] = actual
        expected = expected_nodes.get(spec.table_name, 0)
        if actual != expected:
            mismatches.append(
                {
                    "kind": "node",
                    "table": spec.table_name,
                    "neo4j_name": spec.neo4j_name,
                    "expected": expected,
                    "actual": actual,
                }
            )

    for spec in EDGE_LOAD_SPECS:
        cypher = f"MATCH ()-[r:{spec.neo4j_name}]->() RETURN count(r) AS cnt"
        record = session.run(cypher).single()
        actual = int(record["cnt"]) if record is not None else 0
        live_edges[spec.neo4j_name] = actual
        expected = expected_edges.get(spec.table_name, 0)
        if actual != expected:
            mismatches.append(
                {
                    "kind": "edge",
                    "table": spec.table_name,
                    "neo4j_name": spec.neo4j_name,
                    "expected": expected,
                    "actual": actual,
                }
            )

    return {
        "passed": len(mismatches) == 0,
        "total_live_nodes": sum(live_nodes.values()),
        "total_expected_nodes": sum(expected_nodes.values()),
        "total_live_edges": sum(live_edges.values()),
        "total_expected_edges": sum(expected_edges.values()),
        "live_nodes": live_nodes,
        "live_edges": live_edges,
        "mismatches": mismatches,
    }


def upload_graph_to_neo4j(
    *,
    graph_dir: Path | str = DEFAULT_GRAPH_GOLD_DIR,
    uri: str | None = None,
    username: str | None = None,
    password: str | None = None,
    database: str | None = None,
    batch_size: int = 1000,
    dry_run: bool = False,
    verify_only: bool = False,
    driver: Any | None = None,
    max_retries: int = 3,
    base_backoff_seconds: float = 1.0,
) -> dict[str, Any]:
    """Validate, create Neo4j schema constraints/indexes, and bulk-load Gold Graph Parquets."""
    t0 = time.perf_counter()
    base = Path(graph_dir)

    resolved_uri = uri or os.getenv("NEO4J_URI") or ""
    resolved_user = username or os.getenv("NEO4J_USERNAME") or "neo4j"
    resolved_pass = password if password is not None else (os.getenv("NEO4J_PASSWORD") or "")
    resolved_db = database or os.getenv("NEO4J_DATABASE") or "neo4j"

    # Dry-run: validate all 18 Parquet files and return plan with zero network calls
    if dry_run:
        table_counts = validate_graph_parquet_dir(base)
        plan = []
        for spec in ALL_LOAD_SPECS:
            rows = table_counts[spec.table_name]
            batches = math.ceil(rows / batch_size) if rows > 0 else 0
            plan.append(
                {
                    "table_name": spec.table_name,
                    "entity_kind": spec.entity_kind,
                    "neo4j_name": spec.neo4j_name,
                    "rows": rows,
                    "batches": batches,
                    "cypher": spec.cypher,
                }
            )
        summary = {
            "mode": "dry_run",
            "graph_dir": str(base),
            "batch_size": batch_size,
            "constraints_and_indexes_count": len(CONSTRAINTS_AND_INDEXES),
            "constraints_and_indexes": list(CONSTRAINTS_AND_INDEXES),
            "total_nodes": sum(table_counts[s.table_name] for s in NODE_LOAD_SPECS),
            "total_relationships": sum(table_counts[s.table_name] for s in EDGE_LOAD_SPECS),
            "load_plan": plan,
            "elapsed_seconds": round(time.perf_counter() - t0, 2),
        }
        print(
            f"[DRY-RUN] Validated 18 Parquet tables in {base}: "
            f"{summary['total_nodes']:,} nodes, {summary['total_relationships']:,} edges, "
            f"{len(CONSTRAINTS_AND_INDEXES)} DDL statements, batch_size={batch_size}.",
            flush=True,
        )
        return summary

    # Connect to Neo4j (or use injected driver for offline tests)
    owns_driver = driver is None
    if driver is None:
        if not resolved_uri or not resolved_pass:
            raise ValueError(
                "NEO4J_URI and NEO4J_PASSWORD must be set (via env or arguments) "
                "when running without --dry-run."
            )
        print(
            f"Connecting to Neo4j at {resolved_uri} (user={resolved_user}, "
            f"password={mask_secret(resolved_pass)}, db={resolved_db})...",
            flush=True,
        )
        driver = GraphDatabase.driver(resolved_uri, auth=(resolved_user, resolved_pass))

    try:
        if hasattr(driver, "verify_connectivity"):
            driver.verify_connectivity()

        with driver.session(database=resolved_db) as session:
            if verify_only:
                verification = verify_neo4j_counts(session, base)
                print(
                    f"[VERIFY-ONLY] Live Neo4j parity passed={verification['passed']} "
                    f"(nodes={verification['total_live_nodes']:,}/{verification['total_expected_nodes']:,}, "
                    f"edges={verification['total_live_edges']:,}/{verification['total_expected_edges']:,})",
                    flush=True,
                )
                return {
                    "mode": "verify_only",
                    "graph_dir": str(base),
                    "database": resolved_db,
                    "verification": verification,
                    "elapsed_seconds": round(time.perf_counter() - t0, 2),
                }

            # Full load: validate local Parquet files first
            validate_graph_parquet_dir(base)

            print(
                f"[1/3] Applying {len(CONSTRAINTS_AND_INDEXES)} UNIQUE constraints & indexes...",
                flush=True,
            )
            ddl_applied = apply_constraints_and_indexes(
                session,
                max_retries=max_retries,
                base_backoff_seconds=base_backoff_seconds,
            )

            print(f"[2/3] Loading 7 Node tables (batch_size={batch_size})...", flush=True)
            node_stats: dict[str, dict[str, int]] = {}
            for spec in NODE_LOAD_SPECS:
                rows_loaded, batches = load_table_batches(
                    session,
                    spec,
                    base / spec.filename,
                    batch_size=batch_size,
                    max_retries=max_retries,
                    base_backoff_seconds=base_backoff_seconds,
                )
                node_stats[spec.table_name] = {
                    "rows": rows_loaded,
                    "batches": batches,
                }
                print(
                    f"      -> :{spec.neo4j_name} ({rows_loaded:,} rows in {batches} batches)",
                    flush=True,
                )

            print(f"[3/3] Loading 11 Edge tables (batch_size={batch_size})...", flush=True)
            edge_stats: dict[str, dict[str, int]] = {}
            for spec in EDGE_LOAD_SPECS:
                rows_loaded, batches = load_table_batches(
                    session,
                    spec,
                    base / spec.filename,
                    batch_size=batch_size,
                    max_retries=max_retries,
                    base_backoff_seconds=base_backoff_seconds,
                )
                edge_stats[spec.table_name] = {
                    "rows": rows_loaded,
                    "batches": batches,
                }
                print(
                    f"      -> [:{spec.neo4j_name}] ({rows_loaded:,} rows in {batches} batches)",
                    flush=True,
                )

            verification = verify_neo4j_counts(session, base)

        elapsed = round(time.perf_counter() - t0, 2)
        summary = {
            "mode": "upload",
            "graph_dir": str(base),
            "database": resolved_db,
            "password": mask_secret(resolved_pass),
            "batch_size": batch_size,
            "ddl_applied": ddl_applied,
            "node_stats": node_stats,
            "edge_stats": edge_stats,
            "verification": verification,
            "elapsed_seconds": elapsed,
        }
        print(
            f"DONE in {elapsed}s: Neo4j upload complete "
            f"(parity_passed={verification['passed']}).",
            flush=True,
        )
        return summary
    finally:
        if owns_driver and driver is not None:
            driver.close()


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Idempotent bulk loader for Gold Knowledge Graph Parquets -> Neo4j AuraDB."
    )
    parser.add_argument(
        "--graph-dir",
        type=Path,
        default=DEFAULT_GRAPH_GOLD_DIR,
        help="Directory containing the 18 Gold Graph Parquet files.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Rows per UNWIND $rows transaction batch (default: 1000).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate Parquet files and print Cypher load plan without connecting to Neo4j.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Query live Neo4j counts by label/type and compare against graph_build_summary.json.",
    )
    args = parser.parse_args()

    upload_graph_to_neo4j(
        graph_dir=args.graph_dir,
        batch_size=args.batch_size,
        dry_run=args.dry_run,
        verify_only=args.verify_only,
    )


if __name__ == "__main__":
    main()
