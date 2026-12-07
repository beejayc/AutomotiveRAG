# Sprint 7 Walkthrough — Docker, GitHub Actions CI/CD & Production Deployment (Railway + Vercel)

- **Sprint:** Sprint 7
- **Date:** 2026-12-07
- **Status:** `AWAITING_HUMAN_REVIEW`

---

## 1. Summary of Deliverables

Packaged the **AutoSafety Intelligence** FastAPI backend for **Railway** (lean CPU-only Docker container with pre-cached FastEmbed and spaCy models) and the Next.js frontend for **Vercel**, with automated **GitHub Actions CI/CD** pipelines and a step-by-step production deployment runbook.

### Files Created / Modified
1. **CPU Production Dependency Packaging (`pyproject.toml`, `uv.lock`, `src/rag/guardrails/pii_scrubber.py`):**
   - Moved `fastembed-gpu` and `nvidia-*` CUDA wheels to `[project.optional-dependencies] gpu` so default `uv sync` and Railway Docker builds install lightweight CPU-only `fastembed` + `onnxruntime`.
   - Pinned `en-core-web-sm==3.8.0` directly in `pyproject.toml` dependencies (via `[tool.hatch.metadata] allow-direct-references = true`) so `uv sync` deterministically installs the spaCy English model locally, in CI, and in Docker.
   - Added `ruff>=0.8.0` to `dev` dependencies with `[tool.ruff]` config (`py312`, `E`/`F`/`W`).
   - Hardened `_is_allowlisted_span` in `src/rag/guardrails/pii_scrubber.py` with greedy 1–3 word phrase matching so `en_core_web_sm` never over-redacts multi-word vehicle names such as `"Tesla Model 3"`.
2. **Railway Backend Container (`Dockerfile`, `railway.toml`):**
   - `Dockerfile`: `python:3.12-slim` + `uv`, installs locked production deps (`--no-dev`), copies only `src/`, pre-warms `en_core_web_sm` + CPU FastEmbed models (`BAAI/bge-base-en-v1.5`, `Qdrant/bm25`) into `/app/.fastembed_cache`, runs as non-root `appuser`, exposes `${PORT:-8000}` with `--proxy-headers`, and includes a `/health` `HEALTHCHECK`.
   - `railway.toml`: Configures Dockerfile builder, `healthcheckPath = "/health"`, `healthcheckTimeout = 120`, and `restartPolicyType = "ON_FAILURE"`.
3. **Vercel Frontend Configuration (`frontend/vercel.json`):**
   - Configures Next.js framework preset (`npm ci`, `npm run build`) and security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
4. **GitHub Actions CI/CD (`.github/workflows/ci.yml`, `.github/workflows/deploy.yml`):**
   - `ci.yml`: Runs on push/PR to `main`/`master` with 4 jobs:
     1. `secret-scan` (`gitleaks/gitleaks-action@v2`)
     2. `backend-checks` (`ruff check`, explicit PRD Presidio Zero-PII & Urgent Banner gate `tests/rag/test_guardrails.py`, and full `tests/rag/` suite)
     3. `frontend-checks` (`npm ci`, `npm run typecheck`, `npm run lint`, `npm run build`)
     4. `docker-smoke` (`docker build` + `.env` absence check)
   - `deploy.yml`: Triggered after `CI` succeeds on push to `main`/`master` (or manually via `workflow_dispatch`):
     1. `deploy-railway`: Deploys backend via `@railway/cli` and polls `${RAILWAY_PUBLIC_URL}/health`.
     2. `deploy-vercel`: Pulls Vercel production config, builds, and deploys `frontend/` via `vercel` CLI.
5. **Production Runbook (`docs/deployment-runbook.md`):**
   - Complete checklist covering Railway PostgreSQL attachment, Railway/Vercel/GitHub Actions env vars & secrets, Qdrant Cloud, Langfuse Cloud, OpenRouter monthly spend caps, and post-deploy smoke tests.

---

## 2. Verification Results

- **Backend Lint & RAG Suite:**
  ```bash
  uv run ruff check src/rag/ tests/rag/ && uv run pytest tests/rag/ -v
  ```
  - `ruff check` → `All checks passed!`
  - `pytest tests/rag/` → `68 passed, 0 failed` (including all 21 Presidio Zero-PII & Urgent Banner guardrail tests under `en_core_web_sm`)
- **Frontend Verification:**
  ```bash
  cd frontend && npm run typecheck && npm run lint && npm run build
  ```
  - `tsc --noEmit` → `0 errors`
  - `next lint` → `✔ No ESLint warnings or errors`
  - `next build` → `✓ Compiled successfully in 4.8s`
- **Local Docker Build & Live Container Smoke Test:**
  ```bash
  docker build -t autosafety-rag-backend:local .
  docker run --rm --entrypoint sh autosafety-rag-backend:local -c 'test ! -f /app/.env && echo NO_ENV_VERIFIED'
  docker run -d --name autosafety-smoke -p 8001:8000 --env-file .env autosafety-rag-backend:local
  curl -fsS http://127.0.0.1:8001/health
  ```
  - Image built cleanly (`content size: 1.02GB`, CPU-only FastEmbed + `en_core_web_sm` pre-cached).
  - Verified `NO_ENV_VERIFIED` (no `.env` baked into `/app`).
  - Live container responded `HTTP 200`: `{"status":"ok","checks":{"qdrant":"ok","postgres":"ok","presidio":"ok"}}`.

---

## 3. Next Steps to Go Live

Follow [docs/deployment-runbook.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/docs/deployment-runbook.md) to:
1. Push your branch to GitHub so `.github/workflows/ci.yml` runs on GitHub Actions.
2. Create the Railway service + PostgreSQL plugin and paste the production variables.
3. Import the repo in Vercel with **Root Directory = `frontend`** and set `NEXT_PUBLIC_API_BASE_URL` + server-only `ADMIN_METRICS_TOKEN`.
4. Add `RAILWAY_TOKEN`, `RAILWAY_PUBLIC_URL`, `VERCEL_TOKEN`, `VERCEL_ORG_ID`, and `VERCEL_PROJECT_ID` to GitHub Actions secrets for automated deployments.
