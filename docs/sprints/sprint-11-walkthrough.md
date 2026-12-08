# Sprint 11 Walkthrough — LangGraph Planner, Smart Merge, Grader Calibration & FastAPI Wiring

## What Was Built (Plain English)
- Upgraded the `query_planner` prompt with a clear routing matrix for **Qdrant-only**, **Knowledge Graph-only**, and **Parallel Qdrant + Graph** planning, explicit descriptions of all 6 `graph_intent` values (`shared_powertrain`, `investigation_lineage`, `defect_stats`, `dtc_component_bridge`, `oem_safety_rollup`, `custom_cypher`), and graph-aware retry guidance; also added `| graph_links=...` annotations in `format_evidence_for_prompt(...)` so the drafter explains graph connections accurately.
- Calibrated `gemini-decision-1`'s `_RELEVANCE_RUBRIC` (levels 2–3) and `grade_chunks(...)` document blocks so graph-verified shared-powertrain sibling recalls, investigation-to-recall lineage, DTC-to-component links, and defect stats are scored as high-relevance (`2–3`) rather than dismissed as tangential.
- Implemented **Smart Merge** in `merge_context_node(...)`: when Qdrant and Neo4j both return the same `(doc_type, source_id)`, it preserves the richer narrative text, keeps the higher `retrieval_score`, OR-merges safety flags (`do_not_drive`, `park_outside`, `crash_flag`, `fire_flag`), and unions deduplicated `graph_relationships`. In `persist_state_node(...)`, top-level `ChatResponse.graph_relationships` is populated **strictly** from surviving graded evidence (never from dropped chunks).
- Wired `neo4j.AsyncGraphDatabase.driver(...)` and `Neo4jGraphRetriever` into FastAPI lifespan (`build_app_container` / `close_app_container`) when `ENABLE_GRAPH_RETRIEVER=true`, and added `"neo4j"` (`"ok"` / `"disabled"` / `"degraded"`) to `GET /health`.
- Also fixed a latent `CanonicalCampaignId.canonical` → `.campaign_id` attribute bug in `nodes.py` uncovered by our campaign-ID graph integration test.

## Files Created / Modified
- [prompts.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/prompts.py) — Upgraded `build_query_planner_system_prompt(enable_graph_retriever=True)` with Hybrid vs. Graph routing matrix, 6 `graph_intent` descriptions, retry guidance, and `| graph_links=...` formatting.
- [gemini_decision.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/llm/gemini_decision.py) — Calibrated `_RELEVANCE_RUBRIC` levels 2–3 and added `| graph_links=...` context tags in `grade_chunks(...)`.
- [nodes.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/nodes.py) — Added `graph_intent` preservation/clearing in `_canonicalize_sub_query`, graph-aware worker timeout in `retrieve_worker_node`, Smart Merge in `merge_context_node`, surviving-only `ChatResponse.graph_relationships` extraction in `persist_state_node`, and fixed `canon.campaign_id`.
- [dependencies.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/dependencies.py) & [routes.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/routes.py) — Registered `Neo4jGraphRetriever` + `neo4j_driver` in FastAPI lifespan with clean async shutdown, and added `"neo4j"` probe to `GET /health`.
- [test_graph_flow.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_graph_flow.py) & [test_api.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_api.py) — Added 5 end-to-end offline tests covering parallel Qdrant+Neo4j Smart Merge, dropped graph item isolation, feature-flag-off downgrade, urgent `DO_NOT_DRIVE` recall hoisting via graph, `/health` Neo4j statuses, and `/api/v1/chat` `graph_relationships` serialization.

## How It Works (Quick Flow)

```mermaid
flowchart LR
    QP["query_planner<br/>(Hybrid + Graph Matrix)"] -- "Send(qdrant_hybrid)" --> QR["QdrantHybridRetriever"]
    QP -- "Send(knowledge_graph)" --> NGR["Neo4jGraphRetriever"]
    QR --> MC["merge_context<br/>(Smart Merge by doc_type+source_id)"]
    NGR --> MC
    MC --> CG["context_grader (gemini-decision-1)<br/>(Calibrated for multi-hop/sibling links)"]
    CG --> RD["response_drafter<br/>(sees | graph_links=...)"]
    RD --> RV["response_validator<br/>(Presidio + Urgent Banner + DIY)"]
    RV --> PS["persist_state<br/>(ChatResponse.graph_relationships<br/>from surviving chunks only)"]
```

## Verification & Test Results
- **Lint:**
  ```bash
  uv run ruff check src/rag/ tests/rag/
  ```
  - Result: `All checks passed!`
- **Sprint 11 LangGraph, API & LLM Tests:**
  ```bash
  uv run pytest tests/rag/test_graph_flow.py tests/rag/test_api.py tests/rag/test_llm_clients.py -v
  ```
  - Result: `30 passed in 3.42s`
- **Full Regression Suite:**
  ```bash
  uv run pytest tests/ -q
  ```
  - Result: `180 passed, 0 failed` (0 regressions across all RAG + ingestion tests)

## How You Can Review / Test It Locally
```bash
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/test_graph_flow.py tests/rag/test_api.py -v
```

## Ready for Next Sprint?
- [x] Parallel Qdrant + Neo4j fan-out, Smart Merge, and surviving-only `ChatResponse.graph_relationships` verified end-to-end offline.
- [x] Urgent `DO_NOT_DRIVE` recalls discovered via graph traversal hoist into `urgent_advisories` and pass guardrails.
- [x] `GET /health` reports `neo4j` (`disabled` / `ok` / `degraded`).
- [x] 180/180 tests pass with 0 regressions.
- **Note for Sprint 12 (Frontend UI & `/admin` Telemetry):** `ChatResponse.graph_relationships` is now emitted by `/api/v1/chat` and `/api/v1/chat/stream` and ready to be rendered by `GraphConnectionsCard.tsx` in `ResponseCard.tsx`, with `execution_trace.datasources_queried` carrying `"knowledge_graph"` for `graph_used` / `graph_query_rate` telemetry.
