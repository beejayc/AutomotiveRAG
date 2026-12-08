# Sprint 10 Walkthrough — Graph Config, Schemas & `Neo4jGraphRetriever` (Hybrid Cypher Engine)

## What Was Built (Plain English)
- Extended `RagSettings` with typed Neo4j AuraDB configuration (`neo4j_uri`, `neo4j_username`, masked `SecretStr` `neo4j_password`, `neo4j_database`, `enable_graph_text_to_cypher`, timeout, and max results) and updated `validate_production_secrets()` to require Neo4j secrets only when `ENABLE_GRAPH_RETRIEVER=true`.
- Extended the Pydantic contracts (`GraphIntent`, `GraphRelationship`, `SubQuery.graph_intent`, `EvidenceItem.graph_relationships`, and additive top-level `ChatResponse.graph_relationships` while keeping `human_summary` strictly as the first field).
- Built a strict **Read-Only Cypher Guardrail** (`src/rag/retrieval/cypher_guard.py`) that strips comments safely, blocks all write/admin/procedure clauses (`CREATE`, `MERGE`, `DELETE`, `DETACH`, `SET`, `REMOVE`, `DROP`, `CALL`, `LOAD CSV`, `FOREACH`, `APOC.`, `DBMS.`), rejects multi-statement semicolons, requires `MATCH` + `RETURN`, and clamps `LIMIT`.
- Built `Neo4jGraphRetriever` (`datasource_name = "knowledge_graph"`) implementing **5 deterministic parameterized Cypher templates** (`shared_powertrain`, `investigation_lineage`, `defect_stats`, `dtc_component_bridge`, `oem_safety_rollup`) plus a **guarded read-only Text-to-Cypher fallback** (`custom_cypher`) and natural-language passage verbalizer that preserves `DO_NOT_DRIVE` / `PARK_OUTSIDE` flags, maps `defect_stats` strictly to `owner_report`, and attaches structured `GraphRelationship` paths.

## Files Created / Modified
- [config.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/config.py) — Added Neo4j AuraDB fields (`SecretStr` password) and conditional production secret enforcement.
- [schemas.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/schemas.py) — Added `GraphIntent`, `GraphRelationship`, `SubQuery.graph_intent`, `EvidenceItem.graph_relationships`, and `ChatResponse.graph_relationships`.
- [cypher_guard.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/cypher_guard.py) — Read-only Cypher validator (`validate_readonly_cypher`, `UnsafeCypherError`).
- [knowledge_graph.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/knowledge_graph.py) — `Neo4jGraphRetriever` with 5 Cypher templates, guarded Text-to-Cypher fallback, and passage/relationship verbalizers.
- [__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/__init__.py) — Exported `Neo4jGraphRetriever`, `UnsafeCypherError`, and `validate_readonly_cypher`.
- [test_knowledge_graph.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_knowledge_graph.py) — 28 offline tests covering 18 adversarial Cypher injection/write cases, all 5 templates, valid + blocked Text-to-Cypher fallback, `SecretStr` masking, and `ChatResponse` field ordering.

## How It Works (Quick Flow)

```mermaid
flowchart LR
    SQ["SubQuery<br/>(datasource=knowledge_graph,<br/>optional graph_intent)"] --> ROUTER["Intent Dispatch"]
    ROUTER -- "5 Core Patterns" --> TPL["Parameterized Cypher Templates<br/>(shared_powertrain, investigation_lineage,<br/>defect_stats, dtc_component_bridge,<br/>oem_safety_rollup)"]
    ROUTER -- "custom_cypher" --> LLM["Fast LLM Text-to-Cypher"]
    LLM --> GUARD["validate_readonly_cypher()<br/>(Blocks writes/APOC/semicolons + clamps LIMIT)"]
    TPL --> READ["Neo4j session.execute_read()<br/>(with timeout)"]
    GUARD --> READ
    READ --> VERB["Natural-Language Verbalizer<br/>-> EvidenceItem[] + GraphRelationship[]"]
```

## Verification & Test Results
- **Lint:**
  ```bash
  uv run ruff check src/rag/ tests/rag/
  ```
  - Result: `All checks passed!`
- **Sprint 10 + Config/Schema Tests:**
  ```bash
  uv run pytest tests/rag/test_knowledge_graph.py tests/rag/test_config_and_schemas.py -v
  ```
  - Result: `42 passed in 0.85s` (28 Sprint 10 tests + 14 config/schema tests)
- **Full Regression Suite:**
  ```bash
  uv run pytest tests/ -q
  ```
  - Result: `175 passed, 0 failed` (0 regressions across all RAG + ingestion tests)

## How You Can Review / Test It Locally
```bash
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/test_knowledge_graph.py -v
```

## Ready for Next Sprint?
- [x] 100% of Cypher injection and write-guardrail tests pass offline (18 adversarial cases blocked).
- [x] All 5 Cypher templates and hybrid Text-to-Cypher fallback verified offline with mocked Neo4j async driver.
- [x] `defect_stats` strictly enforces `doc_type="complaint"` / `source_authority="owner_report"`, and urgent recall flags (`do_not_drive`, `park_outside`) are preserved.
- [x] 175/175 tests pass with 0 regressions.
- **Note for Sprint 11 (LangGraph & FastAPI Wiring):** `Neo4jGraphRetriever` is exported from `rag.retrieval` and conforms to `RetrieverAdapter` (`datasource_name = "knowledge_graph"`), ready to be registered in `build_app_container(...)` and paired with smart `(doc_type, source_id)` merging in `merge_context_node(...)`.
