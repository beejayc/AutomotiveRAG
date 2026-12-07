# Production Deployment Runbook — AutoSafety Intelligence (Railway + Vercel)

This runbook walks through deploying the **AutoSafety Intelligence** RAG backend to **Railway** (Docker container + managed PostgreSQL) and the Next.js web app to **Vercel**, plus configuring **GitHub Actions CI/CD**, **Qdrant Cloud**, **Langfuse Cloud**, and **OpenRouter** spend caps.

---

## 1. Pre-Deployment Checklist

- [ ] **GitHub repo** is pushed to `main` (or `master`) with zero committed `.env` files.
- [ ] **Qdrant Cloud** cluster is active with collection `automotive_safety_v1` populated and payload indexes built.
- [ ] **OpenRouter** account has a monthly spend cap set (recommended: **\$20–\$50/mo** hard cap in OpenRouter → *Keys* → *Credit Limit*).
- [ ] **Google AI Studio** API key (`GOOGLE_API_KEY`) is enabled for `v1beta` `gemini-decision-1`.
- [ ] **Langfuse Cloud** project created (recommended for `APP_ENV=production`) with public/secret keys copied.
- [ ] **Admin Bearer Token** generated for `/api/v1/metrics/summary`:
  ```bash
  openssl rand -hex 32
  ```

---

## 2. Backend Deployment — Railway (FastAPI + PostgreSQL)

### Step 2.1: Create Railway Project & Managed PostgreSQL
1. Go to [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub Repo** → select `AutomotiveRAG`.
2. Railway automatically detects [railway.toml](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/railway.toml) and builds the root [Dockerfile](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/Dockerfile).
3. Inside the same Railway project, click **+ New** → **Database** → **Add PostgreSQL**.
4. Wait for PostgreSQL to provision, then open the backend service → **Variables**.

### Step 2.2: Configure Railway Environment Variables
Set the following variables on the **backend service** (never commit these to git):

| Variable | Value / Source | Required |
|---|---|---|
| `APP_ENV` | `production` | Yes |
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (Railway reference variable) | Yes |
| `OPENROUTER_API_KEY` | Your OpenRouter API key (`sk-or-v1-...`) | Yes |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Yes |
| `OPENROUTER_PLANNER_MODEL` | `google/gemini-4-hydrogen` | Yes |
| `OPENROUTER_DRAFTER_MODEL` | `google/gemini-3.8-flash` | Yes |
| `OPENROUTER_FAST_MODEL` | `google/gemini-3.8-flash` | Yes |
| `GOOGLE_API_KEY` | Your Google AI Studio API key (`v1beta`) | Yes |
| `DECISION_MODEL` | `gemini-decision-1` | Yes |
| `DECISION_BACKEND` | `gemini` | Yes |
| `QDRANT_URL` | Your Qdrant Cloud cluster URL (`https://<id>.gcp.cloud.qdrant.io`) | Yes |
| `QDRANT_API_KEY` | Your Qdrant Cloud API key | Yes |
| `QDRANT_COLLECTION` | `automotive_safety_v1` | Yes |
| `ADMIN_METRICS_TOKEN` | Generated 64-char hex token (must match Vercel) | Yes |
| `CORS_ALLOW_ORIGINS` | Your custom Vercel domain (e.g., `https://autosafety.yourdomain.com`) — `*.vercel.app` is already allowed by regex | Optional |
| `LANGFUSE_PUBLIC_KEY` | `pk-lf-...` from Langfuse Cloud | Recommended |
| `LANGFUSE_SECRET_KEY` | `sk-lf-...` from Langfuse Cloud | Recommended |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Recommended |
| `ENABLE_GRAPH_RETRIEVER` | `false` | Yes (Phase 1) |
| `EXPOSE_EXECUTION_TRACE` | `false` (or `true` if you want trace cards visible in UI) | Optional |

> **Note on `$PORT`:** Railway injects `PORT` automatically. The Dockerfile entrypoint (`uvicorn rag.api.main:app --host 0.0.0.0 --port ${PORT:-8000}`) binds to it automatically, and `railway.toml` configures `/health` with a 120s healthcheck timeout.

### Step 2.3: Generate Public Domain & Verify Backend
1. Open the backend service → **Settings** → **Networking** → **Generate Domain** (e.g., `https://autosafety-rag-backend-production.up.railway.app`).
2. Verify the deployment:
   ```bash
   curl -fsS https://<your-railway-domain>/health
   # Expected: {"status":"ok","checks":{"qdrant":"ok","postgres":"ok","presidio":"ok"}}
   ```
3. Verify admin metrics protection:
   ```bash
   # Without token -> 401
   curl -i https://<your-railway-domain>/api/v1/metrics/summary
   # With token -> 200
   curl -fsS -H "Authorization: Bearer <ADMIN_METRICS_TOKEN>" \
     "https://<your-railway-domain>/api/v1/metrics/summary?days=7"
   ```

---

## 3. Frontend Deployment — Vercel (Next.js App Router)

### Step 3.1: Import Project on Vercel
1. Go to [vercel.com/new](https://vercel.com/new) → import the `AutomotiveRAG` GitHub repository.
2. **CRITICAL:** Set **Root Directory** to `frontend`.
3. Framework Preset is auto-detected as **Next.js** (using [frontend/vercel.json](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/frontend/vercel.json)).

### Step 3.2: Configure Vercel Environment Variables
Add these under **Project Settings → Environment Variables** (for *Production* and *Preview*):

| Variable | Value | Visibility |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `https://<your-railway-domain>` (no trailing slash) | Browser-exposed (public URL only) |
| `ADMIN_METRICS_TOKEN` | Exact same token set in Railway | **Server-only** (used exclusively in `src/app/api/admin/metrics/route.ts`) |

> **Security Hygiene Check:** Never put `OPENROUTER_API_KEY`, `GOOGLE_API_KEY`, `QDRANT_API_KEY`, `DATABASE_URL`, or `ADMIN_METRICS_TOKEN` into any `NEXT_PUBLIC_*` variable.

### Step 3.3: Deploy & Verify Frontend
1. Click **Deploy**.
2. Open `https://<your-vercel-domain>` and run a test query:
   - `"Are there any safety recalls on a 2022 Honda Civic?"`
   - Confirm SSE stages stream (`Planning → Retrieving → Grading → Drafting → Validating`), `human_summary` leads the card, NHTSA citations link out, and thumbs-up feedback saves.
3. Open `https://<your-vercel-domain>/admin` and confirm the KPI cards and Top Queried Vehicles table populate with `Total Queries >= 1`.

---

## 4. GitHub Actions CI/CD Secrets

To enable automatic deployments via [.github/workflows/deploy.yml](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.github/workflows/deploy.yml) after [.github/workflows/ci.yml](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.github/workflows/ci.yml) passes, configure these **GitHub Repository Secrets** (*Settings → Secrets and variables → Actions*):

| Secret | How to Obtain |
|---|---|
| `RAILWAY_TOKEN` | Railway → Account/Project Settings → Tokens (Project Token recommended) |
| `RAILWAY_SERVICE_NAME` | Exact service name in Railway (defaults to `autosafety-rag-backend`) |
| `RAILWAY_PUBLIC_URL` | `https://<your-railway-domain>` (used for post-deploy `/health` smoke check) |
| `VERCEL_TOKEN` | Vercel → Account Settings → Tokens |
| `VERCEL_ORG_ID` | From `frontend/.vercel/project.json` after running `npx vercel link` in `frontend/` |
| `VERCEL_PROJECT_ID` | From `frontend/.vercel/project.json` after running `npx vercel link` in `frontend/` |

---

## 5. Local Docker Verification Commands

```bash
# Build production container locally (CPU FastEmbed + spaCy en_core_web_sm pre-cached)
docker build -t autosafety-rag-backend:local .

# Run locally passing .env at runtime (never baked into image)
docker run --rm -p 8001:8000 --env-file .env autosafety-rag-backend:local

# Verify /health in another terminal
curl -fsS http://localhost:8001/health
```
