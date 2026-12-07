# Sprint 6 Walkthrough — Simple Vercel Frontend App + `/admin` Usage Dashboard

- **Sprint:** Sprint 6
- **Date:** 2026-12-06
- **Status:** `APPROVED_BY_HUMAN`

---

## 1. Summary of Deliverables

Built the responsive Next.js 15 (App Router + TypeScript + Tailwind CSS v4) web application in `frontend/`, ready for Vercel deployment and aligned 1:1 with every FastAPI endpoint and Pydantic schema from Sprint 5.

### Files Created
1. **Next.js App Scaffold & Configuration:**
   - `frontend/package.json` & `frontend/package-lock.json`
   - `frontend/tsconfig.json`, `frontend/next.config.ts`, `frontend/postcss.config.mjs`, `frontend/eslint.config.mjs`
   - `frontend/.env.example` (`NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`, optional `API_BASE_URL`, server-only `ADMIN_METRICS_TOKEN=`)
   - `frontend/src/app/globals.css` & `frontend/src/app/layout.tsx`
2. **TypeScript API Contracts & Client (`frontend/src/types/rag.ts`, `frontend/src/lib/api.ts`):**
   - Exact 1:1 TypeScript mirrors for all 15 Pydantic models in `src/rag/schemas.py` (`ChatRequest`, `ChatResponse`, `UrgentAdvisory`, `VehicleContext`, `AnswerBody`, `OwnerReportEvidence`, `EvidenceByAuthority`, `EvidenceItem`, `CitationItem`, `GuardrailReport`, `ExecutionTrace`, `FeedbackRequest`, `CitationClickRequest`, `TopVehicleStat`, `MetricsSummaryResponse`).
   - Incremental Fetch SSE parser (`streamChatTurn`) consuming `POST /api/v1/chat/stream` (`event: status`, `event: final`, `event: error`) plus clients for `POST /api/v1/chat`, `GET/DELETE /api/v1/sessions/{session_id}`, `POST /api/v1/feedback`, `POST /api/v1/metrics/citation-click`, `GET /health`, and the server-side admin proxy `GET /api/admin/metrics`.
3. **Safety UI Components:**
   - `frontend/src/components/UrgentBanner.tsx` — High-contrast red (`DO_NOT_DRIVE`) and amber (`PARK_OUTSIDE`) alert cards with campaign ID, official remedy, affected vehicle keys, and tracked NHTSA links.
   - `frontend/src/components/ResponseCard.tsx` — Leads with the prominent `human_summary` card, followed by `UrgentBanner`, rendered `detailed_markdown`, expandable **4-tier Source Authority** sections (`Official Safety`, `Dealer Bulletins`, `OBD-II Reference`, `Unverified Owner Reports`), clickable citation chips (`POST /api/v1/metrics/citation-click`), thumbs up/down feedback (`POST /api/v1/feedback`), follow-up suggestion pills, optional execution trace, `data_as_of` badge, and persistent safety disclaimers.
4. **Pages & Server-Side Admin Proxy:**
   - `frontend/src/app/page.tsx` — Conversational safety chat UI with optional 17-character VIN field, starter prompts, live SSE pipeline stage indicator (`Planning → Retrieving → Grading → Drafting → Validating`), `localStorage` session persistence + backend session sync, and `New Session` reset (`DELETE /api/v1/sessions/{session_id}`).
   - `frontend/src/app/api/admin/metrics/route.ts` — Server-only Next.js Route Handler forwarding `GET /api/v1/metrics/summary?days=<N>` with `Authorization: Bearer ${process.env.ADMIN_METRICS_TOKEN}` (never exposed to the browser).
   - `frontend/src/app/admin/page.tsx` — Usage & safety compliance dashboard displaying 7d/30d/90d lookback selector, KPI cards (Total Queries, Unique Sessions, VIN Lookup Rate, Urgent Alerts, Abstention Rate, PII Redactions, Citation CTR, Helpfulness %, Avg Latency), and Top Queried Vehicles table.

---

## 2. API Contract Alignment Matrix

| Backend Endpoint (`src/rag/api/routes.py`) | Frontend Caller | Contract Status |
|---|---|---|
| `POST /api/v1/chat/stream` (SSE: `status`, `final`, `error`) | `streamChatTurn()` in `frontend/src/lib/api.ts` | Verified 1:1 |
| `POST /api/v1/chat` | `sendChatTurn()` in `frontend/src/lib/api.ts` | Verified 1:1 |
| `GET /api/v1/sessions/{session_id}` | `fetchSession()` in `frontend/src/lib/api.ts` | Verified 1:1 |
| `DELETE /api/v1/sessions/{session_id}` | `deleteSession()` in `frontend/src/lib/api.ts` | Verified 1:1 |
| `POST /api/v1/feedback` | `submitFeedback()` in `frontend/src/lib/api.ts` | Verified 1:1 |
| `POST /api/v1/metrics/citation-click` | `recordCitationClick()` in `frontend/src/lib/api.ts` | Verified 1:1 |
| `GET /api/v1/metrics/summary?days=...` (`Bearer`) | `frontend/src/app/api/admin/metrics/route.ts` → `fetchAdminMetrics()` | Verified 1:1 (server-only token) |
| `GET /health` | `fetchHealth()` in `frontend/src/lib/api.ts` | Verified 1:1 |

---

## 3. Verification Results

- **Typecheck, Lint & Production Build:**
  ```bash
  cd frontend && npm run typecheck && npm run lint && npm run build
  ```
  - `tsc --noEmit` → `0 errors`
  - `next lint` → `✔ No ESLint warnings or errors`
  - `next build` → `✓ Compiled successfully in 6.0s` (routes `/`, `/admin`, `/api/admin/metrics`)
- **Automated Pydantic ↔ TypeScript Contract & Secret-Hygiene Audit:**
  - Verified all `15/15` Pydantic models against `frontend/src/types/rag.ts` with `0` missing fields or mismatches.
  - Verified `0` backend secrets or unexpected `NEXT_PUBLIC_*` variables anywhere in `frontend/src/` (only `NEXT_PUBLIC_API_BASE_URL` is public; `ADMIN_METRICS_TOKEN` is server-only).
- **Backend Regression Check:**
  - `uv run pytest tests/rag/test_api.py -q` → `6 passed`

---

## 4. Local Full-Stack Testing Instructions

1. **Terminal 1 (Backend):**
   ```bash
   uv run uvicorn rag.api.main:app --reload --port 8000
   ```
2. **Terminal 2 (Frontend):**
   Create `frontend/.env.local` from `frontend/.env.example` (matching `ADMIN_METRICS_TOKEN` from root `.env`), then run:
   ```bash
   cd frontend && npm run dev
   ```
3. Open `http://localhost:3000` for the Safety Chat UI and `http://localhost:3000/admin` for the Usage Dashboard.
