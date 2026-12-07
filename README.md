# AutoSafety Intelligence — U.S. Automotive Safety RAG

**AutoSafety Intelligence** is an agentic Retrieval-Augmented Generation (RAG) web application that helps drivers, technicians, and safety researchers get fast, plain-language, citation-backed answers about U.S. vehicle safety—powered by official NHTSA data, live VIN decoding, and strict safety guardrails.

---

## Live Deployment

| Service | URL | Host |
|---|---|---|
| **Web App (Safety Chat UI)** | https://autosafety-rag.vercel.app/ | Vercel (Next.js 15) |
| **Usage & Compliance Dashboard** | https://autosafety-rag.vercel.app/admin | Vercel (Server-Protected Proxy) |
| **Backend API** | https://automotiverag-production.up.railway.app | Railway (FastAPI + PostgreSQL) |
| **API Health Check** | https://automotiverag-production.up.railway.app/health | Railway |

---

## What You Can Ask

- **Safety Recalls & Urgent Advisories:** *"Are there any open safety recalls or Do Not Drive advisories on a 2022 Honda Civic?"*
- **17-Character VIN Lookups:** Enter your 17-character VIN to decode your exact vehicle via NHTSA vPIC and cross-check relevant recalls, investigations, and TSBs (your raw VIN is never echoed in responses or logs).
- **Manufacturer Technical Service Bulletins (TSBs) & ODI Investigations:** *"Are there any NHTSA investigations or TSBs for 2021 Hyundai Santa Fe transmission issues?"*
- **OBD-II Diagnostic Trouble Codes (DTCs):** *"What does check-engine code P0301 mean, and is it safe to keep driving?"*
- **Follow-Up Questions:** Multi-turn session memory tracks your active vehicle across turns.

### Phase 1 Coverage Scope
- **Model Years:** 2018–2026 U.S. vehicles
- **Target Automakers (8 OEMs):** Ford, Toyota, Honda, Chevrolet, Tesla, Hyundai, Kia, Subaru
- **Universal OBD-II Reference:** Generic SAE J2012 diagnostic trouble codes
- **Data Sources:** NHTSA Recalls, ODI Defect Investigations, Manufacturer TSBs, NHTSA Owner Complaints, OBD-II DTCs, and live NHTSA vPIC VIN decoding

---

## Safety & Trust Guardrails

1. **Plain-Language Summary First:** Every response leads with a clear, non-technical summary before diving into citations and technical records.
2. **Urgent Recall Banners:** Automatically highlights `DO_NOT_DRIVE` (red) and `PARK_OUTSIDE` (amber) advisories with campaign IDs and official NHTSA links.
3. **4-Tier Source Authority:** Visually separates **Official Safety** (Recalls & ODI Investigations), **Dealer Bulletins** (TSBs), **OBD-II Reference**, and **Unverified Owner Reports** (Complaints).
4. **Zero-PII Redaction:** Local **Microsoft Presidio** (`en_core_web_sm` + custom VIN and street-address recognizers) scrubs personal names, emails, phone numbers, VINs, and street addresses before responses leave the backend.
5. **No Unsafe DIY Repair Advice:** Calibrated safety checks block fabricated step-by-step mechanical repair instructions and direct users to authorized dealers or certified technicians.
6. **Honest Abstention:** If a vehicle is outside Phase 1 scope or evidence is insufficient, the assistant says so clearly instead of guessing.

---

## Architecture Overview

```mermaid
flowchart LR
    U[User Browser] --> V["Vercel Frontend<br/>Next.js 15 + Tailwind CSS<br/>autosafety-rag.vercel.app"]
    V -- "HTTPS + SSE Stream" --> R["Railway Backend<br/>FastAPI + LangGraph 9-Node Agent"]
    R --> Q["Qdrant Cloud<br/>Hybrid Dense BGE + Sparse BM25 + RRF"]
    R --> VPIC["NHTSA vPIC API<br/>Live 17-Char VIN Decode"]
    R --> PG["Railway PostgreSQL<br/>Checkpoints + Non-PII usage_events"]
    R --> OR["OpenRouter LLMs<br/>Planner & Drafter"]
    R --> GD["Google GenAI v1beta<br/>gemini-decision-1"]
    R --> PR["Local Presidio<br/>Zero-PII & Safety Guardrails"]
```

---

## Quick Start (Local Development)

### Prerequisites
- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ and `npm`
- API credentials for Qdrant Cloud, OpenRouter, and Google AI Studio (`v1beta`)

### 1. Clone & Configure Environment
```bash
git clone <your-repo-url>
cd AutomotiveRAG
cp .env.example .env
# Fill in OPENROUTER_API_KEY, GOOGLE_API_KEY, QDRANT_URL, QDRANT_API_KEY, ADMIN_METRICS_TOKEN
```

### 2. Run the FastAPI Backend (`http://localhost:8000`)
```bash
uv sync
uv run uvicorn rag.api.main:app --reload --port 8000
```
Verify health:
```bash
curl http://localhost:8000/health
```

### 3. Run the Next.js Frontend (`http://localhost:3000`)
```bash
cd frontend
cp .env.example .env.local
# Ensure ADMIN_METRICS_TOKEN in frontend/.env.local matches root .env
npm ci
npm run dev
```
Open http://localhost:3000 for the chat UI and http://localhost:3000/admin for the usage dashboard.

### 4. Run the Production Backend Container Locally (Docker)
```bash
docker build -t autosafety-rag-backend:local .
docker run --rm -p 8001:8000 --env-file .env autosafety-rag-backend:local
curl http://localhost:8001/health
```

---

## Testing & CI/CD

```bash
# Backend lint + full RAG unit, LangGraph, guardrail & API test suite
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/ -v

# Frontend typecheck, lint & production build
cd frontend && npm run typecheck && npm run lint && npm run build
```

GitHub Actions workflows in [`.github/workflows/`](.github/workflows/):
- **`ci.yml`** — Runs on every PR and push to `main`/`master`: Gitleaks secret scan, `ruff`, Presidio Zero-PII & Urgent Banner safety gates, RAG test suite, frontend build, and Docker build hygiene check.
- **`deploy.yml`** — Automatically deploys to Railway and Vercel after `CI` passes on `main`/`master`.

---

## Repository Structure

```text
├── src/
│   ├── rag/                    # Agentic RAG backend (FastAPI, LangGraph, Qdrant, Presidio, Observability)
│   └── ingestion/              # Offline Medallion NHTSA/OBD-II data ingestion pipeline
├── frontend/                   # Next.js 15 App Router web app + /admin dashboard (Vercel)
├── tests/rag/                  # Offline unit, guardrail, LangGraph flow, and API contract tests
├── docs/
│   ├── deployment-runbook.md   # Railway, Vercel, PostgreSQL, Qdrant & CI/CD setup guide
│   └── sprints/                # Sprint 0–7 walkthroughs
├── Dockerfile                  # CPU-only production backend container (Railway)
├── railway.toml                # Railway build & /health deployment config
├── pyproject.toml              # Python dependencies & ruff/pytest config
└── buildstatus.md              # Sprint handoff & status tracker
```

---

## Safety Disclaimer

AutoSafety Intelligence is an informational safety research assistant and **not** a substitute for an authorized dealership, certified automotive technician, or official NHTSA recall verification. Always verify open recalls by VIN at [nhtsa.gov/recalls](https://www.nhtsa.gov/recalls), and immediately follow any official **Do Not Drive** or **Park Outside** advisory.
