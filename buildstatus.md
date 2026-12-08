# Build Status & Sprint Handoff Tracker — AutoSafety Intelligence (RAG)

> **Instructions for Coding Agents:**
> 1. **ALWAYS read this file first** before starting any sprint.
> 2. **Check the Human Review Gate:** Never begin Sprint `N` unless Sprint `N-1` has status **`APPROVED_BY_HUMAN`** (Sprint 0 may begin once the user approves the plan).
> 3. **At the end of your sprint**, update the Sprint Tracker table, append a Handoff Entry below, link `docs/sprints/sprint-XX-walkthrough.md`, set status to **`AWAITING_HUMAN_REVIEW`**, and **STOP**.

---

## 1. Current Active State

| Field | Value |
|---|---|
| **Active Phase** | Phase 2 (`ftr-graph-rag`) — Neo4j AuraDB Knowledge Graph + Hybrid GraphRAG |
| **Current Sprint** | **Sprint 13** (`AWAITING_HUMAN_REVIEW`) |
| **Next Sprint Allowed to Start** | **Phase 2 (`ftr-graph-rag`) Production Cutover** *(once Sprint 13 is approved by Human Reviewer)* |
| **Last Updated** | 2026-12-08 |
| **Locked Architecture Choices** | Backend: **Railway** (FastAPI + Postgres + CPU FastEmbed + Presidio) · Frontend: **Vercel** (Next.js) · Models: **Hybrid** (OpenRouter generative + Direct Google `v1beta` `gemini-decision-1`) · Retrieval v2: **Qdrant Hybrid (`automotive_safety_v1`) + Neo4j AuraDB Free Knowledge Graph + vPIC VIN** · Monitoring: **Langfuse Cloud + Postgres `usage_events`** · CI/CD: **GitHub Actions** |

---

## 2. Sprint Status Tracker

> Allowed Statuses: `NOT_STARTED` | `IN_PROGRESS` | `AWAITING_HUMAN_REVIEW` | `CHANGES_REQUESTED` | `APPROVED_BY_HUMAN` | `DEFERRED_PHASE_2`

| Sprint | Title | Status | Walkthrough Doc | Tests Passing | Human Sign-Off |
|---|---|---|---|---|---|
| **Sprint 0** | Foundation, Config, Schemas & Security Hygiene | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-00-walkthrough.md` | 14/14 Sprint 0 (79/79 full suite) | Approved (2026-12-06) |
| **Sprint 1** | Hybrid LLM & `gemini-decision-1` Client Layer | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-01-walkthrough.md` | 9/9 Sprint 1 (23/23 RAG suite) | Approved (2026-12-06) |
| **Sprint 2** | Qdrant Hybrid Retriever & vPIC VIN Client | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-02-walkthrough.md` | 8/8 Sprint 2 (31/31 RAG suite) | Approved (2026-12-06) |
| **Sprint 3** | Microsoft Presidio PII Scrubber & Safety Guardrails | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-03-walkthrough.md` | 21/21 Sprint 3 (52/52 RAG suite) | Approved (2026-12-06) |
| **Sprint 4** | LangGraph 9-Node Agentic State Machine | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-04-walkthrough.md` | 9/9 Sprint 4 (61/61 RAG, 126/126 full) | Approved (2026-12-06) |
| **Sprint 5** | FastAPI Endpoints, Langfuse & Postgres Metrics | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-05-walkthrough.md` | 6/6 Sprint 5 (67/67 RAG suite) | Approved (2026-12-06) |
| **Sprint 6** | Simple Vercel Frontend + `/admin` Dashboard | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-06-walkthrough.md` | `typecheck` + `lint` + `build` + 15/15 API contracts | Approved (2026-12-06) |
| **Sprint 7** | Docker, GitHub Actions CI/CD & Cloud Deployment | `AWAITING_HUMAN_REVIEW` | `docs/sprints/sprint-07-walkthrough.md` | `docker build` + `/health` 200 + `ruff` + 68/68 RAG + frontend build | Pending |
| **Sprint 8** | Gold Knowledge Graph Builder & Referential Integrity Gate | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-08-walkthrough.md` | 8/8 Sprint 8 (141/141 full suite) + 39,705 nodes / 344,758 edges (G10 RI passed) | Approved (2026-12-08) |
| **Sprint 9** | Neo4j AuraDB Schema Constraints & Idempotent Bulk Loader | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-09-walkthrough.md` | 6/6 Sprint 9 (147/147 full suite) + `--dry-run` validated 18 Parquets | Approved (2026-12-08) |
| **Sprint 10** | Graph Config, Contracts & `Neo4jGraphRetriever` (Hybrid Cypher) | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-10-walkthrough.md` | 28/28 Sprint 10 (175/175 full suite) | Approved (2026-12-08) |
| **Sprint 11** | LangGraph Planner, Smart Merge, Grader Calibration & API Wiring | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-11-walkthrough.md` | 5 new Sprint 11 (30/30 flow+api+llm, 180/180 full suite) | Approved (2026-12-08) |
| **Sprint 12** | Frontend Knowledge Graph Connections UI & `/admin` Graph Telemetry | `APPROVED_BY_HUMAN` | `docs/sprints/sprint-12-walkthrough.md` | 2 new Sprint 12 (10/10 API, 182/182 full suite) + frontend `typecheck`/`lint`/`build` | Approved (2026-12-08) |
| **Sprint 13** | End-to-End Integration, Docker/CI Hygiene & AuraDB Production Cutover | `AWAITING_HUMAN_REVIEW` | `docs/sprints/sprint-13-walkthrough.md` | 182/182 full suite + frontend build + `docker build` (no `.env`) + AuraDB parity (`39,705`/`344,758`) | Pending |

---

## 3. Existing Codebase Baseline (Pre-Sprint 0)

- **Existing Package:** `src/ingestion/` (Offline Medallion pipeline — **do not break**).
- **Reusable Constants & Helpers:**
  - `src/ingestion/config.py` → `TARGET_OEMS`, `MODEL_YEAR_MIN` (2018), `MODEL_YEAR_MAX` (2026), `DEFAULT_DENSE_MODEL_FASTEMBED` (`BAAI/bge-base-en-v1.5`), `DEFAULT_SPARSE_MODEL` (`Qdrant/bm25`).
  - `src/ingestion/qdrant_collection.py` → `COLLECTION_NAME` (`automotive_safety_v1`), `DOC_TYPE_AUTHORITY_MAP`, `PAYLOAD_INDEX_SPECS`.
  - `src/ingestion/canonicalizer.py` → Make/model/vehicle_key normalization.
- **Design Docs Created:**
  - [System Design (RAG).md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/System Design (RAG).md)
  - [Phased Implementation Plan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/Phased Implementation Plan.md)

---

## 4. Sprint Handoff Log

*(Each agent appends a new section below at the end of its sprint before setting status to `AWAITING_HUMAN_REVIEW`.)*

### Sprint 0 — Foundation, Config, Schemas & Security Hygiene (2026-12-05)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-00-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-00-walkthrough.md)
- **Files Created / Modified:**
  - `pyproject.toml`, `uv.lock`
  - `.env.example`, `.dockerignore` (verified `.gitignore`)
  - `src/rag/__init__.py`, `src/rag/config.py`, `src/rag/schemas.py`, `src/rag/state.py`
  - `tests/rag/test_config_and_schemas.py`
  - `docs/sprints/sprint-00-walkthrough.md`
- **Test Results:**
  - `uv run pytest tests/rag/test_config_and_schemas.py -v` → `14 passed, 0 failed`
  - `uv run pytest tests/ -v` → `79 passed, 0 failed` (14 Sprint 0 + 65 existing ingestion tests)
- **Notes / Gotchas for Next Sprint:**
  - `google-genai==3.7.0` and `langchain-openai==1.8.7` are installed and locked in `uv.lock`.
  - `RagSettings` uses `SecretStr | None` for all secrets (`openrouter_api_key`, `google_api_key`, `qdrant_api_key`, `database_url`, `langfuse_secret_key`, `admin_metrics_token`) and re-exports `TARGET_OEMS`, `MODEL_YEAR_MIN`, `MODEL_YEAR_MAX`, `COLLECTION_NAME`, and `DOC_TYPE_AUTHORITY_MAP` from `src/ingestion/`.
  - `EvidenceItem` enforces that `source_authority` matches `DOC_TYPE_AUTHORITY_MAP[doc_type]`.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 1` (Models updated to `google/gemini-4-hydrogen` / `google/gemini-3.8-flash` per System Design)

### Sprint 1 — Hybrid LLM & `gemini-decision-1` Client Layer (2026-12-06)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-01-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-01-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/config.py`, `.env.example`, `Phased Implementation Plan.md`, `tests/rag/test_config_and_schemas.py` (synced updated model defaults)
  - `src/rag/llm/__init__.py`, `src/rag/llm/protocols.py`, `src/rag/llm/openrouter_client.py`, `src/rag/llm/gemini_decision.py`, `src/rag/llm/factory.py`
  - `tests/rag/test_llm_clients.py`
  - `docs/sprints/sprint-01-walkthrough.md`
- **Test Results:**
  - `uv run pytest tests/rag/test_llm_clients.py tests/rag/test_config_and_schemas.py -v` → `23 passed, 0 failed` (9 Sprint 1 + 14 Sprint 0; 0 live API calls)
- **Notes / Gotchas for Next Sprint:**
  - **Locked Default Models for All Upcoming Sprints:** `OPENROUTER_PLANNER_MODEL=google/gemini-4-hydrogen`, `OPENROUTER_DRAFTER_MODEL=google/gemini-3.8-flash`, `OPENROUTER_FAST_MODEL=google/gemini-3.8-flash`, `DECISION_MODEL=gemini-decision-1`.
  - `GeminiDecisionEngine` calls `google.genai.Client(api_key=..., http_options={"api_version": "v1beta"}).decisions.create(model=..., input=..., questions=...)` via `asyncio.to_thread` and implements `IntentClassifier`, `ContextGrader`, and `SafetyDecisionChecker`.
  - `create_decision_engine(settings)` returns `MockDecisionEngine` when `DECISION_BACKEND="mock"`.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 2`

### Sprint 2 — Qdrant Hybrid Retriever & vPIC VIN Client (2026-12-06)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-02-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-02-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/retrieval/__init__.py`, `src/rag/retrieval/base.py`, `src/rag/retrieval/qdrant_hybrid.py`, `src/rag/retrieval/vpic_vin.py`
  - `tests/rag/test_retrieval.py`
  - `docs/sprints/sprint-02-walkthrough.md`
- **Test Results:**
  - `uv run pytest tests/rag/test_retrieval.py -v` → `8 passed, 0 failed` (0.79s, 100% offline)
  - `uv run pytest tests/rag/ -v` → `31 passed, 0 failed` (8 Sprint 2 + 9 Sprint 1 + 14 Sprint 0)
- **Notes / Gotchas for Next Sprint:**
  - `QdrantHybridRetriever` uses lazy-loaded CPU `QueryEmbedder` (`BAAI/bge-base-en-v1.5` + `Qdrant/bm25`) and accepts an injectable `embedder` for offline tests.
  - `VPICVinRetriever` reuses `ingestion.canonicalizer.canonicalize_vpic_record` and never echoes the raw 17-char VIN into `EvidenceItem.text`.
  - `RetrieverRegistry` maps `qdrant_hybrid` and `vpic_vin` today and is ready for Phase 2 `knowledge_graph` drop-in.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 3`

### Sprint 3 — Microsoft Presidio PII Scrubber & Safety Guardrails (2026-12-06)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-03-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-03-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/guardrails/__init__.py`, `src/rag/guardrails/pii_scrubber.py`, `src/rag/guardrails/safety_validator.py`
  - `tests/rag/test_guardrails.py`
  - `docs/sprints/sprint-03-walkthrough.md`
- **Test Results:**
  - `uv run pytest tests/rag/test_guardrails.py -v` → `21 passed, 0 failed` (0 raw PII leaks, 0 automotive over-redactions, 100% urgent banner enforcement)
  - `uv run pytest tests/rag/ -v` → `52 passed, 0 failed` (Sprints 0–3 combined)
- **Notes / Gotchas for Next Sprint:**
  - `PresidioPIIScrubber` auto-selects installed English spaCy models (`en_core_web_sm` preferred in Docker, `en_core_web_lg` used locally) and exposes `.is_loaded` for `/health`.
  - `ResponseGuardrailPipeline.validate(...)` scrubs `human_summary`, `detailed_markdown`, and `owner_report` evidence items, enforces urgent banners, and invokes `SafetyDecisionChecker` for DIY repair detection.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 4`

### Sprint 4 — LangGraph 9-Node Agentic State Machine (2026-12-06)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-04-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-04-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/graph/__init__.py`, `src/rag/graph/prompts.py`, `src/rag/graph/routers.py`, `src/rag/graph/nodes.py`, `src/rag/graph/builder.py`
  - `tests/rag/test_graph_flow.py`
  - `docs/sprints/sprint-04-walkthrough.md`
- **Test Results:**
  - `uv run pytest tests/rag/test_graph_flow.py -v` → `9 passed, 0 failed` (all 6 mandatory paths + routers + out-of-PoC scope, 100% offline with `MemorySaver`)
  - `uv run pytest tests/rag/ -v` → `61 passed, 0 failed` (Sprints 0–4 combined)
  - `uv run pytest tests/ -q` → `126 passed, 0 failed` (61 RAG + 65 existing ingestion tests)
- **Notes / Gotchas for Next Sprint:**
  - `build_rag_graph(deps: GraphDependencies, checkpointer=...)` is ready for FastAPI lifespan wiring (`AsyncPostgresSaver` when `DATABASE_URL` is configured, `MemorySaver` in local tests).
  - `query_planner_node` scopes each `SubQuery.id` with `{turn_id}:r{retry_count}:{sq.id}` so `merge_context_node` cleanly isolates each retrieval batch despite `raw_context`'s `operator.add` reducer across turns and retries.
  - Every module, class, node, router, and helper in `src/rag/graph/` includes comprehensive Google-style docstrings for maintainability.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 5`

### Sprint 5 — FastAPI Endpoints, Langfuse & Postgres Metrics (2026-12-06)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-05-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-05-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/observability/__init__.py`, `src/rag/observability/langfuse_client.py`, `src/rag/observability/usage_repo.py`
  - `src/rag/api/__init__.py`, `src/rag/api/dependencies.py`, `src/rag/api/routes.py`, `src/rag/api/main.py`
  - `tests/rag/test_api.py`
  - `docs/sprints/sprint-05-walkthrough.md`
- **Test Results:**
  - `uv run pytest tests/rag/test_api.py -v` → `6 passed, 0 failed` (all 8 endpoints, SSE ordering, Bearer auth 401/200, KPI rollups, CORS, Langfuse no-op)
  - `uv run pytest tests/rag/ -v` → `67 passed, 0 failed` (Sprints 0–5 combined)
  - AST docstring audit (`src/rag/observability/`, `src/rag/api/`) → `63/63 (100% coverage)`
- **Notes / Gotchas for Next Sprint:**
  - `POST /api/v1/chat/stream` emits `event: status` per LangGraph node and `event: final` with validated `ChatResponse` only after `response_validator` + `persist_state`.
  - `langfuse==5.3.0` uses `CallbackHandler(public_key=..., trace_context=...)` and `Langfuse.create_score(...)`; both degrade cleanly to no-ops when keys are unset.
  - CORS allows `http://localhost:3000`, `https://*.vercel.app`, and any comma-separated `CORS_ALLOW_ORIGINS`.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 6`

### Sprint 6 — Simple Vercel Frontend App + `/admin` Usage Dashboard (2026-12-06)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-06-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-06-walkthrough.md)
- **Files Created / Modified:**
  - `frontend/package.json`, `frontend/package-lock.json`, `frontend/tsconfig.json`, `frontend/next.config.ts`, `frontend/postcss.config.mjs`, `frontend/eslint.config.mjs`, `frontend/.env.example`
  - `frontend/src/types/rag.ts`, `frontend/src/lib/api.ts`
  - `frontend/src/components/UrgentBanner.tsx`, `frontend/src/components/ResponseCard.tsx`
  - `frontend/src/app/globals.css`, `frontend/src/app/layout.tsx`, `frontend/src/app/page.tsx`
  - `frontend/src/app/api/admin/metrics/route.ts`, `frontend/src/app/admin/page.tsx`
  - `docs/sprints/sprint-06-walkthrough.md`
- **Test Results:**
  - `cd frontend && npm run typecheck && npm run lint && npm run build` → `0 TypeScript errors, 0 ESLint warnings/errors, production build succeeded`
  - Automated Pydantic ↔ TypeScript contract audit → `15/15 interfaces matched, 0 secret leaks`
  - `uv run pytest tests/rag/test_api.py -q` → `6 passed, 0 failed`
- **Notes / Gotchas for Next Sprint:**
  - `ADMIN_METRICS_TOKEN` is read exclusively in `frontend/src/app/api/admin/metrics/route.ts` on the server; `NEXT_PUBLIC_API_BASE_URL` is the only browser-exposed variable.
  - `frontend/package-lock.json` is generated and ready for `npm ci && npm run lint && npm run build` in Sprint 7 GitHub Actions CI.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 7`

### Sprint 7 — Docker, GitHub Actions CI/CD & Production Deployment (2026-12-07)
- **Status:** `AWAITING_HUMAN_REVIEW`
- **Walkthrough:** [sprint-07-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-07-walkthrough.md)
- **Files Created / Modified:**
  - `pyproject.toml`, `uv.lock`, `src/rag/guardrails/pii_scrubber.py` (CPU-only `fastembed`, pinned `en-core-web-sm==3.8.0`, `ruff`, multi-word allow-list phrase matching)
  - `Dockerfile`, `railway.toml`, `frontend/vercel.json`
  - `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`
  - `docs/deployment-runbook.md`, `docs/sprints/sprint-07-walkthrough.md`
- **Test Results:**
  - `uv run ruff check src/rag/ tests/rag/` → `All checks passed!`
  - `uv run pytest tests/rag/ -v` → `68 passed, 0 failed` (incl. 21/21 guardrails with `en_core_web_sm`)
  - `cd frontend && npm run typecheck && npm run lint && npm run build` → `0 errors, 0 warnings`
  - `docker build -t autosafety-rag-backend:local .` + live container `/health` smoke test → `HTTP 200 OK` (`qdrant/postgres/presidio: ok`, `.env` excluded)
- **Notes / Gotchas for Production:**
  - Set Vercel **Root Directory** to `frontend`; keep `ADMIN_METRICS_TOKEN` server-only (never `NEXT_PUBLIC_*`).
  - Attach Railway PostgreSQL and set `DATABASE_URL=${{Postgres.DATABASE_URL}}` + `APP_ENV=production`.
  - Add GitHub Actions secrets (`RAILWAY_TOKEN`, `RAILWAY_PUBLIC_URL`, `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`) per `docs/deployment-runbook.md`.
- **Human Review Decision:** `[ ] Approved for Phase 1 Production Release` / `[ ] Changes requested: ...`

### Sprint 8 — Gold Knowledge Graph Builder & Referential Integrity Gate (2026-12-07)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-08-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-08-walkthrough.md)
- **Files Created / Modified:**
  - `src/ingestion/graph_schema.py`
  - `src/ingestion/graph_joins.py`
  - `src/ingestion/build_graph_gold.py`
  - `tests/ingestion/test_graph_gold.py`
  - `docs/sprints/sprint-08-walkthrough.md`
  - `buildstatus.md`
- **Test Results:**
  - `uv run ruff check src/ingestion/graph_schema.py src/ingestion/graph_joins.py src/ingestion/build_graph_gold.py tests/ingestion/test_graph_gold.py` → `All checks passed!`
  - `uv run pytest tests/ingestion/test_graph_gold.py -v` → `8 passed, 0 failed`
  - `uv run pytest tests/ -q` → `141 passed, 0 failed` (8 Sprint 8 + 68 RAG + 65 Phase 1 ingestion)
  - `uv run python -m ingestion.build_graph_gold` → `39,705` nodes (`19.9%` of 200k AuraDB cap), `344,758` relationships (`86.2%` of 400k AuraDB cap), `G10` referential integrity passed (`0` dangling edges, `0` duplicate PKs)
- **Notes / Gotchas for Next Sprint:**
  - All 18 Gold Graph Parquet files (`7` node tables + `11` edge tables) and `graph_build_summary.json` are generated under `data/gold/graph/` with exact PyArrow schemas defined in `src/ingestion/graph_schema.py`.
  - `edges_tsb_vehicle` is the largest edge table (`249,324` rows); Sprint 9's `upload_neo4j.py` should stream/chunk in batches (`batch_size=1000`) using parameterized `UNWIND $rows AS row MERGE ...`.
  - Pre-existing `src/ingestion/__init__.py` has `F401` unused-re-export ruff warnings (left untouched to stay strictly within Sprint 8 scope).
- **Human Review Decision:** `[x] Approved to proceed to Sprint 9`

### Sprint 9 — Neo4j AuraDB Schema Constraints & Idempotent Bulk Loader (2026-12-08)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-09-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-09-walkthrough.md)
- **Files Created / Modified:**
  - `pyproject.toml`, `uv.lock`
  - `.env.example`
  - `src/ingestion/neo4j_schema.py`
  - `src/ingestion/upload_neo4j.py`
  - `tests/ingestion/test_upload_neo4j.py`
  - `docs/sprints/sprint-09-walkthrough.md`
  - `buildstatus.md`
- **Test Results:**
  - `uv run ruff check src/ingestion/neo4j_schema.py src/ingestion/upload_neo4j.py tests/ingestion/test_upload_neo4j.py` → `All checks passed!`
  - `uv run pytest tests/ingestion/test_upload_neo4j.py -v` → `6 passed, 0 failed`
  - `uv run python -m ingestion.upload_neo4j --dry-run` → Validated all 18 Gold Graph Parquet tables (`39,705` nodes, `344,758` edges, `11` DDL statements, `batch_size=1000`) with zero network calls
  - `uv run pytest tests/ -q` → `147 passed, 0 failed` (6 Sprint 9 + 8 Sprint 8 + 68 RAG + 65 Phase 1 ingestion)
- **Notes / Gotchas for Next Sprint:**
  - `neo4j==6.4.1` is locked in `uv.lock` and ready for `neo4j.AsyncGraphDatabase.driver(...)` in Sprint 10's `Neo4jGraphRetriever`.
  - When AuraDB credentials (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`) are added to `.env`, run `uv run python -m ingestion.upload_neo4j` followed by `--verify-only` to populate and verify the live instance.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 10`

### Sprint 10 — Graph Config, Schemas & `Neo4jGraphRetriever` (Hybrid Cypher Engine) (2026-12-08)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-10-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-10-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/config.py`
  - `src/rag/schemas.py`
  - `src/rag/retrieval/cypher_guard.py`
  - `src/rag/retrieval/knowledge_graph.py`
  - `src/rag/retrieval/__init__.py`
  - `tests/rag/test_knowledge_graph.py`
  - `docs/sprints/sprint-10-walkthrough.md`
  - `buildstatus.md`
- **Test Results:**
  - `uv run ruff check src/rag/ tests/rag/` → `All checks passed!`
  - `uv run pytest tests/rag/test_knowledge_graph.py tests/rag/test_config_and_schemas.py -v` → `42 passed, 0 failed` (28 Sprint 10 + 14 config/schema)
  - `uv run pytest tests/ -q` → `175 passed, 0 failed` (0 regressions)
- **Notes / Gotchas for Next Sprint:**
  - `Neo4jGraphRetriever` implements `RetrieverAdapter` (`datasource_name = "knowledge_graph"`), executes strictly via `session.execute_read(...)`, fails closed (`[]`) on unsafe Cypher or Neo4j errors, and attaches structured `GraphRelationship` items to every `EvidenceItem`.
  - `EvidenceItem.graph_relationships` and `ChatResponse.graph_relationships` are now in place for Sprint 11's smart `(doc_type, source_id)` merge in `merge_context_node`, grader rubric calibration in `gemini_decision.py`, and surviving-evidence extraction in `persist_state_node`.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 11`

### Sprint 11 — LangGraph Planner, Smart Merge, Grader Calibration & FastAPI Wiring (2026-12-08)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-11-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-11-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/graph/prompts.py`
  - `src/rag/llm/gemini_decision.py`
  - `src/rag/graph/nodes.py`
  - `src/rag/api/dependencies.py`
  - `src/rag/api/routes.py`
  - `tests/rag/test_graph_flow.py`
  - `tests/rag/test_api.py`
  - `docs/sprints/sprint-11-walkthrough.md`
  - `buildstatus.md`
- **Test Results:**
  - `uv run ruff check src/rag/ tests/rag/` → `All checks passed!`
  - `uv run pytest tests/rag/test_graph_flow.py tests/rag/test_api.py tests/rag/test_llm_clients.py -v` → `30 passed, 0 failed`
  - `uv run pytest tests/ -q` → `180 passed, 0 failed` (0 regressions)
- **Notes / Gotchas for Next Sprint:**
  - `ChatResponse.graph_relationships` is populated strictly from surviving graded evidence and serialized by both `/api/v1/chat` and `/api/v1/chat/stream`.
  - Fixed a latent `CanonicalCampaignId.canonical` → `.campaign_id` attribute bug in `src/rag/graph/nodes.py` when canonicalizing campaign IDs.
  - Ready for Sprint 12: add `graph_used` / `graph_query_rate` to `usage_events` & `MetricsSummaryResponse`, sync `frontend/src/types/rag.ts`, render `GraphConnectionsCard.tsx` in `ResponseCard.tsx`, and add the GraphRAG KPI card to `/admin`.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 12`

### Sprint 12 — Frontend Knowledge Graph Connections UI & `/admin` Telemetry (2026-12-08)
- **Status:** `APPROVED_BY_HUMAN`
- **Walkthrough:** [sprint-12-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-12-walkthrough.md)
- **Files Created / Modified:**
  - `src/rag/schemas.py`
  - `src/rag/observability/usage_repo.py`
  - `src/rag/api/routes.py`
  - `frontend/src/types/rag.ts`
  - `frontend/src/components/GraphConnectionsCard.tsx`
  - `frontend/src/components/ResponseCard.tsx`
  - `frontend/src/app/admin/page.tsx`
  - `tests/rag/test_api.py`
  - `docs/sprints/sprint-12-walkthrough.md`
  - `buildstatus.md`
- **Test Results:**
  - `uv run ruff check src/rag/ tests/rag/` → `All checks passed!`
  - `uv run pytest tests/rag/test_api.py -v` → `10 passed, 0 failed`
  - `cd frontend && npm run typecheck && npm run lint && npm run build` → `0 errors, 0 warnings`
  - `uv run pytest tests/ -q` → `182 passed, 0 failed` (0 regressions)
- **Notes / Gotchas for Next Sprint:**
  - `USAGE_EVENTS_SCHEMA_SQL` includes an idempotent `ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS graph_used BOOLEAN NOT NULL DEFAULT FALSE` migration so existing Railway Postgres databases upgrade cleanly on startup.
  - `GraphConnectionsCard` returns `null` when `relationships.length === 0`, expands by default for `<= 4` links, and collapses by default for `> 4` links.
  - Ready for Sprint 13: add `scripts/smoke_test_graphrag.py`, add GraphRAG gates to `.github/workflows/ci.yml`, update `docs/deployment-runbook.md` and `README.md`, and verify `docker build`.
- **Human Review Decision:** `[x] Approved to proceed to Sprint 13`

### Sprint 13 — End-to-End Integration, CI/CD Hygiene & AuraDB Production Cutover (2026-12-08)
- **Status:** `AWAITING_HUMAN_REVIEW`
- **Walkthrough:** [sprint-13-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-13-walkthrough.md)
- **Files Created / Modified:**
  - `scripts/smoke_test_graphrag.py`
  - `.github/workflows/ci.yml`
  - `docs/deployment-runbook.md`
  - `README.md`
  - `docs/sprints/sprint-13-walkthrough.md`
  - `buildstatus.md`
- **Test Results:**
  - `uv run python -m ingestion.upload_neo4j --verify-only` → `Live Neo4j parity passed=True (nodes=39,705/39,705, edges=344,758/344,758)`
  - `uv run ruff check src/rag/ tests/rag/ scripts/smoke_test_graphrag.py` → `All checks passed!`
  - `uv run python scripts/smoke_test_graphrag.py --dry-run` → `5 canonical GraphRAG queries validated (0 network calls)`
  - `uv run pytest tests/ -q` → `182 passed, 0 failed` (0 regressions)
  - `cd frontend && npm run typecheck && npm run lint && npm run build` → `0 errors, 0 warnings`
  - `docker build -t autosafety-rag-backend:graph-rag .` + `.env` check → `Built cleanly, Verified: no .env inside image`
- **Notes / Gotchas for Production Cutover:**
  - Add `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, `ENABLE_GRAPH_RETRIEVER=true`, and `ENABLE_GRAPH_TEXT_TO_CYPHER=true` to Railway before merging `ftr-graph-rag` into `master`.
  - Set `ENABLE_GRAPH_RETRIEVER=false` in Railway for instant zero-redeploy rollback to Phase 1 Qdrant-only mode.
  - Configure a periodic `GET /health` ping (every 24–48h) to prevent Neo4j AuraDB Free's 72-hour inactivity auto-pause.
- **Human Review Decision:** `[ ] Approved for Final Phase 2 Cutover` / `[ ] Changes requested: ...`

### Template for Next Agent
```markdown
### Sprint XX — <Title> (YYYY-MM-DD)
- **Status:** `AWAITING_HUMAN_REVIEW`
- **Walkthrough:** [sprint-XX-walkthrough.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/sprints/sprint-XX-walkthrough.md)
- **Files Created / Modified:**
  - `path/to/file.py`
- **Test Results:**
  - `<exact pytest / npm command>` → `X passed, 0 failed`
- **Notes / Gotchas for Next Sprint:**
  - <any important interface detail, env var, or caveat>
- **Human Review Decision:** `[ ] Approved to proceed to Sprint XX+1` / `[ ] Changes requested: ...`
```
