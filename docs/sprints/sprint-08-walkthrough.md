# Sprint 8 Walkthrough — Gold Knowledge Graph Builder & Referential Integrity Gate

## What Was Built (Plain English)
- Built the offline Gold Knowledge Graph generator that converts all 6 raw automotive safety datasets (Recalls, Complaints, TSBs, Investigations, EPA Vehicle Specs, and OBDex DTCs) into **7 node tables** and **11 relationship (edge) tables** saved as ZSTD-compressed Parquet files under `data/gold/graph/`.
- Reused the existing Phase 1 parsers (`src/ingestion/parsers.py`), entity canonicalizers (`src/ingestion/canonicalizer.py`), and fan-in deduplicators (`src/ingestion/dedup.py`) so every vehicle key, component ID, recall campaign ID, and DTC code aligns 1-to-1 between Qdrant and Neo4j.
- Implemented all cross-dataset graph joins from `designdocs/schema.md`: EPA ICE/Hybrid & EV shared-powertrain edges (`G8a`/`G8b`) with EV-guard protection (`BLAZER` vs `BLAZER EV`), aggregated complaint defect rollups (`G2`) that collapse 133,741 complaints into 21,368 vehicle-component stat edges, normalized investigation-to-recall lineage (`G5`), and SAE J2012 + keyword DTC-to-component bridges (`G7`).
- Added an automated **Referential Integrity & AuraDB Free-Tier Cap Gate (`G10`)** that verifies 0 dangling edges, 0 duplicate primary keys, and node/relationship counts strictly below Neo4j AuraDB Free limits (200k nodes / 400k relationships).

## Files Created / Modified
- [graph_schema.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/graph_schema.py) — PyArrow schemas for all 7 node tables and 11 edge tables, primary/foreign key registries, and AuraDB Free-Tier budget constants (`200,000` nodes / `400,000` edges).
- [graph_joins.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/graph_joins.py) — Pure, unit-testable join and quality-gate helpers (`B7`, `G1`, `G2`, `G5`, `G7`, `G8a`/`G8b`, `G10`).
- [build_graph_gold.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/build_graph_gold.py) — CLI and library entry point (`build_graph_gold_artifacts`) that writes all 18 Parquet tables plus `data/gold/graph/graph_build_summary.json`.
- [test_graph_gold.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/ingestion/test_graph_gold.py) — 8 offline unit tests verifying EV-guard vehicle rollups, `G8a`/`G8b` powertrain invariants, `G2` defect stats math, `G5` campaign ID normalization, `G7` DTC-to-component mapping, `G10` referential integrity failure/pass paths, and end-to-end 18-Parquet export.

## How It Works (Quick Flow)

```mermaid
flowchart LR
    RAW["dataset/rawdata/<br/>(RCL, CMPL, TSB, INV, EPA, DTC)"] --> PARSE["Existing Parsers & Dedup<br/>(parsers.py + dedup.py)"]
    PARSE --> JOINS["graph_joins.py<br/>(B7, G1, G2, G5, G7, G8a/G8b)"]
    JOINS --> GATE["G10 Referential Integrity<br/>& AuraDB Cap Gate"]
    GATE --> OUT["data/gold/graph/<br/>7 Node + 11 Edge Parquets<br/>+ graph_build_summary.json"]
```

## Verification & Test Results
- **Lint (Sprint 8 files):**
  ```bash
  uv run ruff check src/ingestion/graph_schema.py src/ingestion/graph_joins.py src/ingestion/build_graph_gold.py tests/ingestion/test_graph_gold.py
  ```
  - Result: `All checks passed!` *(Note: pre-existing `src/ingestion/__init__.py` has 71 `F401` re-export warnings untouched to stay strictly within Sprint 8 scope.)*
- **Sprint 8 Unit Tests:**
  ```bash
  uv run pytest tests/ingestion/test_graph_gold.py -v
  ```
  - Result: `8 passed in 0.18s`
- **Full Regression Suite:**
  ```bash
  uv run pytest tests/ -q
  ```
  - Result: `141 passed, 0 failed` (8 Sprint 8 + 68 RAG + 65 Phase 1 ingestion tests)
- **Full Local Gold Knowledge Graph Build (`dataset/rawdata/`):**
  ```bash
  uv run python -m ingestion.build_graph_gold
  ```
  - Completed in `68.41s`:
    - **Nodes:** `39,705 / 200,000` (19.9% of AuraDB Free cap) — 8 manufacturers, 1,797 vehicles, 251 components, 1,351 recalls, 116 investigations, 26,649 TSBs, 9,533 DTCs.
    - **Relationships:** `344,758 / 400,000` (86.2% of AuraDB Free cap) — including 6,337 shared-powertrain edges (`6,287` ICE/Hybrid + `50` EV), 21,368 defect-stats edges (from 133,741 complaints), 46 `LED_TO` investigation-to-recall edges (95.12% join rate on linked investigations), and 18,800 `MAPS_TO_COMPONENT` DTC edges (`14,912` keyword + `3,888` SAE taxonomy).
    - **G10 Gate:** `referential_integrity_passed: true`, `all_gates_passed: true` (`0` dangling edges, `0` duplicate PKs).

## How You Can Review / Test It Locally
```bash
# Run Sprint 8 unit tests
uv run pytest tests/ingestion/test_graph_gold.py -v

# Inspect the generated Gold Knowledge Graph build summary
cat data/gold/graph/graph_build_summary.json
```

## Ready for Next Sprint?
- [x] All 7 node tables and 11 edge tables materialized with exact PyArrow schemas.
- [x] `G10` Referential Integrity Gate and AuraDB Free-Tier Cap Gate passed (`39,705` nodes, `344,758` relationships).
- [x] 141/141 tests pass with 0 regressions.
- **Note for Sprint 9 (`upload_neo4j.py`):** `edges_tsb_vehicle` is the largest edge table (`249,324` rows, ~417 KB Parquet) — batched `UNWIND $rows` with `batch_size=1000` will upload it cleanly in ~250 batches.
