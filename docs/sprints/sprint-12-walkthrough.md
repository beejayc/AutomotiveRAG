# Sprint 12 Walkthrough — Frontend Knowledge Graph Connections UI & `/admin` Telemetry

## What Was Built (Plain English)
- **Backend GraphRAG Telemetry (`schemas.py`, `usage_repo.py`, `routes.py`):**
  - Added `graph_query_rate: float` (`[0.0, 1.0]`) to `MetricsSummaryResponse`.
  - Added `graph_used BOOLEAN NOT NULL DEFAULT FALSE` to `usage_events` (including an idempotent `ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS graph_used BOOLEAN NOT NULL DEFAULT FALSE;` migration inside `USAGE_EVENTS_SCHEMA_SQL` for existing Postgres databases).
  - Updated `usage_event_from_chat_response(...)`, `InMemoryUsageRepo`, and `PostgresUsageRepo` to track `graph_used` whenever `"knowledge_graph"` appears in `execution_trace.datasources_queried` (or `graph_relationships` is populated) and aggregate `graph_query_rate` in `GET /api/v1/metrics/summary`.
- **Frontend TypeScript Contract Parity (`frontend/src/types/rag.ts`):**
  - Added `GraphRelationship` interface matching Pydantic `GraphRelationship` 1:1.
  - Added `graph_relationships` to `ChatResponse` (and optional `graph_relationships` to `EvidenceItem`), `graph_query_rate` to `MetricsSummaryResponse`, and optional `neo4j` to `HealthResponse.checks`.
- **Knowledge Graph Connections UI (`GraphConnectionsCard.tsx` + `ResponseCard.tsx`):**
  - Created `GraphConnectionsCard.tsx`, which renders **only when `relationships.length > 0`** (returning `null` on Qdrant-only answers so there is zero visual clutter).
  - Shows a collapsible header badge (`Knowledge Graph Connections · N verified links`), expanded by default when `<= 4` links and collapsed by default when `> 4` links.
  - Renders each relationship as a scannable pill path (`[source_label: source_id] — RELATIONSHIP_BADGE → [target_label: target_id]` + 1-line `summary`) with distinct subtle color accents by relationship family (`SHARES_POWERTRAIN_WITH`, `LED_TO`, `HAS_DEFECT_STATS`, `MAPS_TO_COMPONENT`, `AFFECTS`, `TARGETS_COMPONENT`).
  - Wired `<GraphConnectionsCard />` into `ResponseCard.tsx` directly below `human_summary` and `UrgentBanner`, above the detailed markdown and 4-tier evidence accordions.
- **`/admin` GraphRAG KPI (`frontend/src/app/admin/page.tsx`):**
  - Added a **GraphRAG Usage Rate** KPI card displaying `graph_query_rate` as a percentage alongside the existing KPIs in a clean 3×3 grid.
- **API & Contract Parity Tests (`tests/rag/test_api.py`):**
  - Added `test_metrics_summary_graph_query_rate_aggregation` (verifying Postgres DDL migration + `0.5` rollup across 1 Qdrant-only turn and 1 GraphRAG turn) and `test_pydantic_typescript_graph_contract_parity` (verifying `rag.ts` mirrors all Sprint 12 Pydantic fields).

## Files Created / Modified
- [schemas.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/schemas.py) — Added `graph_query_rate` to `MetricsSummaryResponse`.
- [usage_repo.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/observability/usage_repo.py) — Added `graph_used` column + idempotent `ALTER TABLE` migration, `UsageEvent.graph_used`, and `graph_query_rate` aggregation in both `InMemoryUsageRepo` and `PostgresUsageRepo`.
- [routes.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/routes.py) — Updated `/health` docstrings to include `neo4j`.
- [rag.ts](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/frontend/src/types/rag.ts) — Added `GraphRelationship`, `ChatResponse.graph_relationships`, `MetricsSummaryResponse.graph_query_rate`, and `HealthResponse.checks.neo4j`.
- [GraphConnectionsCard.tsx](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/frontend/src/components/GraphConnectionsCard.tsx) — New collapsible, color-coded Knowledge Graph Connections card component.
- [ResponseCard.tsx](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/frontend/src/components/ResponseCard.tsx) — Rendered `<GraphConnectionsCard />` below `human_summary` and `UrgentBanner` when `graph_relationships` is non-empty.
- [page.tsx](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/frontend/src/app/admin/page.tsx) — Added **GraphRAG Usage Rate** KPI card and balanced 3×3 KPI grid.
- [test_api.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_api.py) — Added 2 Sprint 12 tests for `graph_query_rate` aggregation and Pydantic ↔ TypeScript parity.

## How It Works (Quick Flow)

```mermaid
flowchart LR
    API["POST /api/v1/chat<br/>(ChatResponse)"] --> RC["ResponseCard.tsx"]
    RC --> HS["1. human_summary"]
    RC --> UB["2. UrgentBanner"]
    RC -- "graph_relationships.length > 0" --> GCC["2b. GraphConnectionsCard<br/>(expanded <= 4, collapsed > 4)"]
    RC --> EV["3-4. Markdown + 4-Tier Evidence"]
    API -- "datasources_queried contains<br/>knowledge_graph" --> UR["usage_repo.py<br/>(usage_events.graph_used)"]
    UR --> MS["GET /api/v1/metrics/summary<br/>(graph_query_rate)"]
    MS --> AD["/admin Dashboard<br/>(GraphRAG Usage Rate KPI)"]
```

## Verification & Test Results
- **Backend Lint:**
  ```bash
  uv run ruff check src/rag/ tests/rag/
  ```
  - Result: `All checks passed!`
- **Sprint 12 API & Contract Parity Tests:**
  ```bash
  uv run pytest tests/rag/test_api.py -v
  ```
  - Result: `10 passed in 2.85s`
- **Frontend Typecheck, Lint & Production Build:**
  ```bash
  cd frontend && npm run typecheck && npm run lint && npm run build
  ```
  - Result: `tsc --noEmit` (0 errors), `next lint` (`✔ No ESLint warnings or errors`), `next build` (`✓ Compiled successfully`, 6/6 static pages generated)
- **Full Regression Suite:**
  ```bash
  uv run pytest tests/ -q
  ```
  - Result: `182 passed, 0 failed` (0 regressions across all RAG + ingestion tests)

## How You Can Review / Test It Locally
```bash
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/test_api.py -v
cd frontend && npm run typecheck && npm run lint && npm run build
```

## Ready for Next Sprint?
- [x] `npm run typecheck`, `npm run lint`, and `npm run build` pass with `0` errors and `0` warnings.
- [x] `ResponseCard` hides `GraphConnectionsCard` completely when `graph_relationships` is empty and renders color-coded pill paths when Neo4j links are present.
- [x] `/admin` displays **GraphRAG Usage Rate** backed by `usage_events.graph_used` and `MetricsSummaryResponse.graph_query_rate`.
- [x] 182/182 backend tests pass with 0 regressions.
- **Note for Sprint 13 (E2E Integration, CI/CD Hygiene & AuraDB Cutover):** All Phase 2 backend and frontend code is now complete and verified offline. Sprint 13 adds `scripts/smoke_test_graphrag.py`, updates `.github/workflows/ci.yml` with the Cypher Read-Only Guardrail Gate + Graph ingestion tests, updates `docs/deployment-runbook.md` and `README.md`, and verifies `docker build`.
