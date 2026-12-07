# Sprint 5 Walkthrough — FastAPI Endpoints, Langfuse & Postgres Metrics

## What Was Built (Plain English)
- **Built the FastAPI HTTP & SSE server (`src/rag/api/`):** Exposes all 8 endpoints from `System Design (RAG).md` §8 — synchronous `/api/v1/chat`, SSE streaming `/api/v1/chat/stream`, session inspection & deletion (`/api/v1/sessions/{session_id}`), feedback & citation click tracking, admin-authenticated `/api/v1/metrics/summary`, and the `/health` readiness probe.
- **Safe SSE streaming (zero unredacted token leaks):** `POST /api/v1/chat/stream` emits `event: status` progress frames per LangGraph node transition and emits `event: final` with the validated, Presidio-scrubbed `ChatResponse` **only after** `response_validator` and `persist_state` complete.
- **Integrated Langfuse Cloud tracing & scoring (`src/rag/observability/langfuse_client.py`):** Builds `langfuse.langchain.CallbackHandler` (Langfuse v5 compatible) and records safety/helpfulness scores (`pii_redactions`, `urgent_banner_verified`, `diy_repair_blocked`, `urgent_triggered`, `user_helpful`), degrading gracefully to no-ops when keys are unset in local dev or CI.
- **Built the non-PII `usage_events` analytics repository (`src/rag/observability/usage_repo.py`):** Provides both `PostgresUsageRepo` (async `psycopg_pool.AsyncConnectionPool` with `init_schema()`, KPI aggregation SQL, and `ping()`) and `InMemoryUsageRepo` for offline testing, powering the Sprint 6 `/admin` dashboard without storing raw PII.
- **Verified 100% docstring coverage:** All 63 modules, classes, and functions across `src/rag/observability/` and `src/rag/api/` include Google-style docstrings.

## Files Created / Modified
- [src/rag/observability/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/observability/__init__.py) — Package exports for Langfuse helpers and usage analytics repos.
- [src/rag/observability/langfuse_client.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/observability/langfuse_client.py) — Graceful no-op Langfuse client, `CallbackHandler` factory, and `record_langfuse_scores(...)`.
- [src/rag/observability/usage_repo.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/observability/usage_repo.py) — `UsageEvent`, `UsageRepo` protocol, `PostgresUsageRepo` (`usage_events` DDL + SQL KPI rollups), and `InMemoryUsageRepo`.
- [src/rag/api/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/__init__.py) — Package exports for `app`, `create_app`, `AppContainer`, `router`, `limiter`, and `verify_admin_token`.
- [src/rag/api/dependencies.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/dependencies.py) — Lifespan container wiring (`AsyncPostgresSaver` / `MemorySaver`, Qdrant, vPIC, Presidio, LangGraph) and constant-time Bearer token verification.
- [src/rag/api/routes.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/routes.py) — All 8 FastAPI endpoints with `slowapi` rate limiting (`30/minute` on chat routes) and SSE framing.
- [src/rag/api/main.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/api/main.py) — `create_app(...)` factory, Vercel-ready CORS middleware, exception handlers, and module-level `app` for `uvicorn rag.api.main:app`.
- [tests/rag/test_api.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_api.py) — 6 offline async API tests covering `/health`, `/chat`, `/chat/stream` SSE ordering, `/sessions/{id}` CRUD, `/feedback`, `/metrics/citation-click`, Bearer auth (`401`/`200`) on `/metrics/summary`, Langfuse no-op, and CORS.

## How It Works (Quick Flow)
```mermaid
flowchart LR
    CLIENT["Next.js Frontend / Client"] -->|POST /api/v1/chat or /chat/stream| API["FastAPI Routes\n(slowapi + CORS)"]
    API -->|ainvoke / astream| GRAPH["Compiled LangGraph\n(9-Node State Machine)"]
    GRAPH -->|Checkpoint| PG_CKPT["AsyncPostgresSaver\n(or MemorySaver)"]
    API -->|Non-PII UsageEvent| REPO["PostgresUsageRepo\n(or InMemoryUsageRepo)"]
    API -->|Callback + Scores| LF["Langfuse Cloud\n(Graceful No-Op if unset)"]
    ADMIN["/admin Proxy\n(Bearer Token)"] -->|GET /api/v1/metrics/summary| API
```

## Verification & Test Results
- `uv run pytest tests/rag/test_api.py -v` → **6 passed, 0 failed** (3.46s, 100% offline)
- `uv run pytest tests/rag/ -v` → **67 passed, 0 failed** (Sprints 0–5 combined; 5.87s)
- AST docstring audit (`src/rag/observability/*.py`, `src/rag/api/*.py`) → **63/63 (100% coverage)**

## How You Can Review / Test It Locally
Run the Sprint 5 API & observability suite:
```bash
uv run pytest tests/rag/test_api.py -v
```
Start the FastAPI server locally (uses `MemorySaver` + `InMemoryUsageRepo` when `DATABASE_URL` is unset):
```bash
uv run uvicorn rag.api.main:app --reload --port 8000
```
Check health in another terminal:
```bash
curl -s http://localhost:8000/health | jq
```

## Ready for Next Sprint?
- [x] All 8 FastAPI endpoints implemented and verified (`chat`, `chat/stream`, `sessions GET/DELETE`, `feedback`, `metrics/citation-click`, `metrics/summary`, `health`).
- [x] SSE `event: status` frames emit per node and `event: final` emits only after `response_validator` + `persist_state`.
- [x] `GET /api/v1/metrics/summary` enforces `Authorization: Bearer <ADMIN_METRICS_TOKEN>` (`401` without/wrong token, `200` with valid token).
- [x] 100% docstring coverage across all Sprint 5 modules, classes, and functions.
- **Notes for Sprint 6 (Vercel Frontend + `/admin` Dashboard):**
  - `POST /api/v1/chat/stream` emits standard SSE events: `event: status` (`{node, stage, session_id, turn_id}`) and `event: final` (full `ChatResponse` JSON with `human_summary` first).
  - CORS already allows `http://localhost:3000` and `https://*.vercel.app` (plus optional `CORS_ALLOW_ORIGINS`).
  - `/admin` should proxy `GET /api/v1/metrics/summary?days=7` server-side using `process.env.ADMIN_METRICS_TOKEN`.
