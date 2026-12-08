# Sprint 13 Walkthrough — End-to-End Integration, CI/CD Hygiene & AuraDB Production Cutover

## What Was Built (Plain English)
- **Live GraphRAG Benchmark Smoke Test (`scripts/smoke_test_graphrag.py`):**
  - Created an opt-in manual verification script (never run in offline CI) supporting `--dry-run`, in-process execution against `.env`, and `--base-url <url>` execution against a running FastAPI backend (local or Railway).
  - Verifies Neo4j AuraDB connectivity (`verify_connectivity()` or `GET /health`) and runs all **5 canonical GraphRAG benchmark queries** (shared powertrain, investigation-to-recall lineage, component defect stats, DTC-to-component bridge, and a hybrid Qdrant + Graph query), printing latency, `status`, `datasources_queried`, `graph_relationships`, and `human_summary`.
- **GitHub Actions CI GraphRAG Safety & Ingestion Gates (`.github/workflows/ci.yml`):**
  - Added `scripts/smoke_test_graphrag.py` to the `ruff` lint step.
  - Added explicit **Phase 2 Gate — Cypher Read-Only Guardrail & Knowledge Graph Retriever** (`uv run pytest tests/rag/test_knowledge_graph.py -v`).
  - Added explicit **Phase 2 Gate — Gold Graph Builder & Neo4j Loader (Offline)** (`uv run pytest tests/ingestion/test_graph_gold.py tests/ingestion/test_upload_neo4j.py -v`) alongside the existing Presidio Zero-PII & Urgent Banner gates, full RAG suite, frontend build, and Docker `.env` hygiene check.
- **Production Deployment Runbook (`docs/deployment-runbook.md`):**
  - Added **Section 6: Phase 2 — Neo4j AuraDB Setup & Production Cutover**, covering AuraDB Free provisioning, `build_graph_gold` + `upload_neo4j` + `--verify-only` parity check (`39,705` nodes / `344,758` relationships), Railway env vars (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, `ENABLE_GRAPH_RETRIEVER=true`, `ENABLE_GRAPH_TEXT_TO_CYPHER=true`), live `/health` + `smoke_test_graphrag.py` verification, 72-hour AuraDB Free inactivity keep-warm hygiene, and instant zero-redeploy rollback (`ENABLE_GRAPH_RETRIEVER=false`).
- **README (`README.md`):**
  - Documented Phase 2 Hybrid GraphRAG (Neo4j AuraDB Knowledge Graph), added a 5-pattern **GraphRAG Query Examples** table, updated the Mermaid Architecture Overview, added the Read-Only Cypher Guardrail, and documented Quick Start Graph upload commands & CI gates.

## Files Created / Modified
- [smoke_test_graphrag.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/scripts/smoke_test_graphrag.py) — Opt-in 5-query live GraphRAG benchmark script (`--dry-run`, in-process, and `--base-url` modes).
- [ci.yml](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.github/workflows/ci.yml) — Added Cypher Read-Only Guardrail Gate, Gold Graph / Neo4j Loader offline tests, and script lint.
- [deployment-runbook.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/deployment-runbook.md) — Added Phase 2 Neo4j AuraDB setup, Railway env vars, keep-warm hygiene, and instant rollback procedure.
- [README.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/README.md) — Documented Phase 2 Hybrid GraphRAG, architecture diagram, query examples, read-only Cypher guardrail, and Sprint 13 CI/scripts updates.

## How It Works (Quick Flow)

```mermaid
flowchart LR
    PR["PR / Push to master"] --> CI["GitHub Actions CI"]
    CI --> G1["Gitleaks + Ruff"]
    CI --> G2["Presidio Zero-PII &<br/>Urgent Banner Gate"]
    CI --> G3["Cypher Read-Only &<br/>Graph Ingestion Gates"]
    CI --> G4["Next.js Typecheck,<br/>Lint & Build"]
    CI --> G5["Docker Build &<br/>No-.env Hygiene"]
    G1 & G2 & G3 & G4 & G5 --> DEP["deploy.yml → Railway + Vercel"]
    DEP --> ST["scripts/smoke_test_graphrag.py<br/>(--base-url Railway)"]
```

## Verification & Test Results
- **Live AuraDB Parity Verification (Pre-Sprint 13 Cutover):**
  ```bash
  uv run python -m ingestion.upload_neo4j --verify-only
  ```
  - Result: `[VERIFY-ONLY] Live Neo4j parity passed=True (nodes=39,705/39,705, edges=344,758/344,758)`
- **Lint & Smoke Test Dry-Run:**
  ```bash
  uv run ruff check src/rag/ tests/rag/ scripts/smoke_test_graphrag.py
  uv run python scripts/smoke_test_graphrag.py --dry-run
  ```
  - Result: `All checks passed!` + 5 canonical GraphRAG benchmark queries listed cleanly (0 network calls).
- **Full Backend Regression Suite (Ingestion + RAG + Cypher Guardrails + Presidio + API):**
  ```bash
  uv run pytest tests/ -q
  ```
  - Result: `182 passed, 0 failed` (0 regressions)
- **Frontend Typecheck, Lint & Production Build:**
  ```bash
  cd frontend && npm run typecheck && npm run lint && npm run build
  ```
  - Result: `0 errors, 0 warnings` (`next build` compiled cleanly, 6/6 static pages generated)
- **Docker Production Build & Secret Hygiene Check:**
  ```bash
  docker build -t autosafety-rag-backend:graph-rag .
  docker run --rm --entrypoint sh autosafety-rag-backend:graph-rag -c "test ! -f /app/.env"
  ```
  - Result: `autosafety-rag-backend:graph-rag` built cleanly (`neo4j` driver + FastEmbed + Presidio bundled) and `Verified: no .env inside image`.

## How You Can Review / Test It Locally
```bash
# Offline verification
uv run ruff check src/rag/ tests/rag/ scripts/smoke_test_graphrag.py
uv run pytest tests/ -q
cd frontend && npm run typecheck && npm run lint && npm run build

# Optional live 5-query GraphRAG smoke test against AuraDB
uv run python scripts/smoke_test_graphrag.py
# Or against a running server:
uv run python scripts/smoke_test_graphrag.py --base-url http://localhost:8000
```

## Ready for Production Cutover?
- [x] Full backend test suite (182/182) passes 100% with 0 regressions.
- [x] CI workflow enforces Gitleaks, `ruff`, Presidio Zero-PII, Urgent Banner, Cypher Read-Only Guardrail, Graph ingestion/loader tests, Next.js build, and Docker `.env` hygiene.
- [x] Frontend production build and Docker container build succeed cleanly with zero secret leaks.
- [x] Live Neo4j AuraDB parity verified (`39,705` nodes / `344,758` relationships).
- **Next Action After Human Sign-Off:** Add the Neo4j AuraDB environment variables in Railway, merge `ftr-graph-rag` → `master` via PR, and verify `GET /health` + `smoke_test_graphrag.py --base-url https://<your-railway-domain>`.
