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
| `ENABLE_GRAPH_RETRIEVER` | `true` (set `false` to disable Neo4j / instant Phase 1 rollback) | Yes |
| `ENABLE_GRAPH_TEXT_TO_CYPHER` | `true` (guarded read-only Cypher fallback) | Optional |
| `NEO4J_URI` | `neo4j+s://<instance-id>.databases.neo4j.io` (from AuraDB Console) | Required when `ENABLE_GRAPH_RETRIEVER=true` |
| `NEO4J_USERNAME` | AuraDB username (e.g., `neo4j` or `<instance-id>`) | Required when `ENABLE_GRAPH_RETRIEVER=true` |
| `NEO4J_PASSWORD` | AuraDB generated password | Required when `ENABLE_GRAPH_RETRIEVER=true` |
| `NEO4J_DATABASE` | AuraDB database name (e.g., `neo4j` or `<instance-id>`) | Required when `ENABLE_GRAPH_RETRIEVER=true` |
| `EXPOSE_EXECUTION_TRACE` | `false` (or `true` if you want trace cards visible in UI) | Optional |

> **Note on `$PORT`:** Railway injects `PORT` automatically. The Dockerfile entrypoint (`uvicorn rag.api.main:app --host 0.0.0.0 --port ${PORT:-8000}`) binds to it automatically, and `railway.toml` configures `/health` with a 120s healthcheck timeout.

### Step 2.3: Generate Public Domain & Verify Backend
1. Open the backend service → **Settings** → **Networking** → **Generate Domain** (e.g., `https://autosafety-rag-backend-production.up.railway.app`).
2. Verify the deployment:
   ```bash
   curl -fsS https://<your-railway-domain>/health
   # Expected: {"status":"ok","checks":{"qdrant":"ok","postgres":"ok","presidio":"ok","neo4j":"ok"}}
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

---

## 6. Phase 2: Neo4j AuraDB Setup & Production Cutover

AutoSafety Intelligence Phase 2 adds a **Neo4j AuraDB Free** Knowledge Graph (`39,705` nodes / `344,758` relationships — comfortably within AuraDB Free's 200k node / 400k relationship limits) queried in parallel with Qdrant Hybrid Search.

### Step 6.1: Provision Neo4j AuraDB Free
1. Open [console.neo4j.io](https://console.neo4j.io/) → **Create instance** → **AuraDB Free**.
2. Pick the region closest to your Railway backend (e.g., `us-east1` / `us-east-1`) and choose **Create empty instance**.
3. Save the generated credentials file outside the repository and record:
   - `NEO4J_URI` (`neo4j+s://<8-char-instance-id>.databases.neo4j.io` — always use the Instance ID, not the display name)
   - `NEO4J_USERNAME` (matches the downloaded `.txt` file, e.g., `neo4j` or `<instance-id>`)
   - `NEO4J_PASSWORD` (shown once)
   - `NEO4J_DATABASE` (matches the downloaded `.txt` file, e.g., `neo4j` or `<instance-id>`)

### Step 6.2: Build Gold Graph Parquets & Upload Idempotently
From your local workstation (with Neo4j credentials configured in local `.env`):

```bash
# 1. Build the 18 Gold Graph Parquet tables + G10 Referential Integrity Gate
uv run python -m ingestion.build_graph_gold

# 2. Dry-run validation (0 network calls)
uv run python -m ingestion.upload_neo4j --dry-run

# 3. Apply 7 UNIQUE constraints + 4 indexes and bulk-load via MERGE (idempotent)
uv run python -m ingestion.upload_neo4j

# 4. Verify live AuraDB node & relationship parity against graph_build_summary.json
uv run python -m ingestion.upload_neo4j --verify-only
# Expected: [VERIFY-ONLY] Live Neo4j parity passed=True (nodes=39,705/39,705, edges=344,758/344,758)
```

### Step 6.3: Enable GraphRAG on Railway & Verify Cutover
1. In Railway → backend service → **Variables**, set:
   - `NEO4J_URI=neo4j+s://<instance-id>.databases.neo4j.io`
   - `NEO4J_USERNAME=<your-username>`
   - `NEO4J_PASSWORD=<your-password>`
   - `NEO4J_DATABASE=<your-database>`
   - `ENABLE_GRAPH_RETRIEVER=true`
   - `ENABLE_GRAPH_TEXT_TO_CYPHER=true`
2. Wait for Railway to restart and confirm `/health` reports `"neo4j": "ok"`:
   ```bash
   curl -fsS https://<your-railway-domain>/health
   ```
3. Run the opt-in 5-query GraphRAG smoke test against the live deployment:
   ```bash
   uv run python scripts/smoke_test_graphrag.py --base-url https://<your-railway-domain>
   ```
4. Open `https://<your-vercel-domain>/admin` and confirm the **GraphRAG Usage Rate** KPI card increments (Postgres automatically migrates `usage_events.graph_used` on startup via `ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS graph_used BOOLEAN NOT NULL DEFAULT FALSE`).

### Step 6.4: AuraDB Free 72-Hour Inactivity Keep-Warm Hygiene
- Neo4j AuraDB Free automatically **pauses** instances after **72 hours (3 days)** of zero query activity (and deletes them after 30 days paused).
- To keep your free instance warm, configure a lightweight external uptime monitor (e.g., UptimeRobot, Cron-job.org, or a daily GitHub Actions cron) to send `GET https://<your-railway-domain>/health` once every **24–48 hours**. Because `/health` executes `neo4j_driver.verify_connectivity()`, it keeps AuraDB active with negligible load.
- If an instance ever pauses, click **Resume** in `console.neo4j.io` — the backend's retry/degradation logic automatically recovers once AuraDB returns to `Running`.

### Step 6.5: Instant Zero-Redeploy Rollback
If Neo4j AuraDB experiences an outage or you want to revert to Phase 1 (Qdrant-only) immediately:
1. In Railway → backend service → **Variables**, set:
   ```dotenv
   ENABLE_GRAPH_RETRIEVER=false
   ```
2. Railway restarts the existing container with zero code changes or redeploys:
   - `GET /health` returns `"status": "ok"` with `"neo4j": "disabled"`.
   - `query_planner` automatically routes all queries to Qdrant Hybrid + vPIC VIN.
   - `ResponseCard` hides `GraphConnectionsCard` automatically whenever `graph_relationships` is empty.
