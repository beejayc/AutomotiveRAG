# Sprint 9 Walkthrough — Neo4j AuraDB Schema Constraints & Idempotent Bulk Loader

## What Was Built (Plain English)
- Added the official `neo4j` Python driver (`neo4j>=5.25.0`, locked at `6.4.1` in `uv.lock`) and documented Neo4j AuraDB environment variable placeholders (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, `ENABLE_GRAPH_RETRIEVER`, `ENABLE_GRAPH_TEXT_TO_CYPHER`) in `.env.example`.
- Defined the full Neo4j Knowledge Graph DDL in `src/ingestion/neo4j_schema.py`: **7 `UNIQUE` constraints** (one per canonical node label), **4 secondary lookup indexes**, and **18 idempotent `UNWIND $rows AS row MERGE ... SET ...` Cypher loaders** (7 node tables + 11 relationship tables).
- Built the bulk loader CLI and library (`src/ingestion/upload_neo4j.py`) that validates all 18 local Gold Parquet files, applies constraints/indexes first, loads all 7 node tables before any of the 11 edge tables in configurable batches (`batch_size=1000`) with retry/backoff on transient AuraDB errors, masks `NEO4J_PASSWORD` in all logs/summaries, and verifies live Neo4j counts against `graph_build_summary.json`.
- Added `--dry-run` (validates Parquet files + prints load plan with zero network calls) and `--verify-only` (checks live AuraDB parity without writing).

## Files Created / Modified
- [pyproject.toml](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/pyproject.toml) & `uv.lock` — Added `"neo4j>=5.25.0"` to production dependencies.
- [.env.example](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.env.example) — Added `# Neo4j AuraDB Knowledge Graph (Phase 2)` empty placeholders.
- [neo4j_schema.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/neo4j_schema.py) — Deterministic DDL list (`CONSTRAINTS_AND_INDEXES`) and declarative `NODE_LOAD_SPECS` / `EDGE_LOAD_SPECS` using `UNWIND $rows` + `MERGE`.
- [upload_neo4j.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/upload_neo4j.py) — Idempotent batched Neo4j AuraDB loader with retry/backoff, secret masking, `--dry-run`, and `--verify-only`.
- [test_upload_neo4j.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/ingestion/test_upload_neo4j.py) — 6 offline unit tests verifying DDL-first and nodes-before-edges ordering, batch splitting, `UNWIND`/`MERGE` idempotency, zero-network `--dry-run`, `--verify-only` mismatch detection, transient error retry, and password masking.

## How It Works (Quick Flow)

```mermaid
flowchart LR
    PQ["data/gold/graph/<br/>18 Parquet Tables"] --> VAL["validate_graph_parquet_dir()<br/>(PyArrow schema check)"]
    VAL --> DDL["Step 1: Apply 7 UNIQUE Constraints<br/>+ 4 Secondary Indexes"]
    DDL --> NODES["Step 2: Batched UNWIND/MERGE<br/>7 Node Tables (39,705 rows)"]
    NODES --> EDGES["Step 3: Batched UNWIND/MERGE<br/>11 Edge Tables (344,758 rows)"]
    EDGES --> VER["verify_neo4j_counts()<br/>100% Parity vs graph_build_summary.json"]
```

## Verification & Test Results
- **Lint (Sprint 9 files):**
  ```bash
  uv run ruff check src/ingestion/neo4j_schema.py src/ingestion/upload_neo4j.py tests/ingestion/test_upload_neo4j.py
  ```
  - Result: `All checks passed!`
- **Sprint 9 Offline Unit Tests:**
  ```bash
  uv run pytest tests/ingestion/test_upload_neo4j.py -v
  ```
  - Result: `6 passed in 0.43s`
- **Local Gold Graph Dry-Run:**
  ```bash
  uv run python -m ingestion.upload_neo4j --dry-run
  ```
  - Result: `[DRY-RUN] Validated 18 Parquet tables in data/gold/graph: 39,705 nodes, 344,758 edges, 11 DDL statements, batch_size=1000.`
- **Full Regression Suite:**
  ```bash
  uv run pytest tests/ -q
  ```
  - Result: `147 passed, 0 failed` (6 Sprint 9 + 8 Sprint 8 + 68 RAG + 65 Phase 1 ingestion tests)

## How You Can Review / Test It Locally
```bash
# Run offline unit tests + dry-run validation against local Gold Parquet files
uv run pytest tests/ingestion/test_upload_neo4j.py -v
uv run python -m ingestion.upload_neo4j --dry-run

# Optional: Once NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD are set in .env:
uv run python -m ingestion.upload_neo4j --batch-size 1000
uv run python -m ingestion.upload_neo4j --verify-only
```

## Ready for Next Sprint?
- [x] `neo4j>=5.25.0` locked in `uv.lock` and `.env.example` updated with empty placeholders.
- [x] All 7 `UNIQUE` constraints + 4 indexes and all 18 idempotent `UNWIND/MERGE` Cypher specs verified offline.
- [x] `--dry-run` validates all 18 local Gold Parquet files with zero network calls.
- [x] 147/147 tests pass with 0 regressions.
- **Note for Sprint 10 (`Neo4jGraphRetriever`):** `neo4j==6.4.1` is installed and provides `neo4j.AsyncGraphDatabase.driver(...)` for async read-only Cypher queries in `src/rag/retrieval/knowledge_graph.py`.
