# Build Status & Sprint Handoff Tracker — AutoSafety Intelligence (RAG)

> **Instructions for Coding Agents:**
> 1. **ALWAYS read this file first** before starting any sprint.
> 2. **Check the Human Review Gate:** Never begin Sprint `N` unless Sprint `N-1` has status **`APPROVED_BY_HUMAN`** (Sprint 0 may begin once the user approves the plan).
> 3. **At the end of your sprint**, update the Sprint Tracker table, append a Handoff Entry below, link `docs/sprints/sprint-XX-walkthrough.md`, set status to **`AWAITING_HUMAN_REVIEW`**, and **STOP**.

---

## 1. Current Active State

| Field | Value |
|---|---|
| **Active Phase** | Phase 1 (v1) — Qdrant Hybrid Retrieval + Railway Backend + Vercel Frontend |
| **Current Sprint** | None (Design & Plan Complete — Ready for **Sprint 0** upon human approval) |
| **Next Sprint Allowed to Start** | **Sprint 0** *(pending human go-ahead)* |
| **Last Updated** | 2026-12-05 |
| **Locked Architecture Choices** | Backend: **Railway** (FastAPI + Postgres + CPU FastEmbed + Presidio) · Frontend: **Vercel** (Next.js) · Models: **Hybrid** (OpenRouter generative + Direct Google `v1beta` `gemini-decision-1`) · Retrieval v1: **Qdrant Hybrid (`automotive_safety_v1`) + vPIC VIN** (Graph deferred to Sprint 8) · Monitoring: **Langfuse Cloud + Postgres `usage_events`** · CI/CD: **GitHub Actions** |

---

## 2. Sprint Status Tracker

> Allowed Statuses: `NOT_STARTED` | `IN_PROGRESS` | `AWAITING_HUMAN_REVIEW` | `CHANGES_REQUESTED` | `APPROVED_BY_HUMAN` | `DEFERRED_PHASE_2`

| Sprint | Title | Status | Walkthrough Doc | Tests Passing | Human Sign-Off |
|---|---|---|---|---|---|
| **Sprint 0** | Foundation, Config, Schemas & Security Hygiene | `NOT_STARTED` | `docs/sprints/sprint-00-walkthrough.md` | — | Pending |
| **Sprint 1** | Hybrid LLM & `gemini-decision-1` Client Layer | `NOT_STARTED` | `docs/sprints/sprint-01-walkthrough.md` | — | Pending |
| **Sprint 2** | Qdrant Hybrid Retriever & vPIC VIN Client | `NOT_STARTED` | `docs/sprints/sprint-02-walkthrough.md` | — | Pending |
| **Sprint 3** | Microsoft Presidio PII Scrubber & Safety Guardrails | `NOT_STARTED` | `docs/sprints/sprint-03-walkthrough.md` | — | Pending |
| **Sprint 4** | LangGraph 9-Node Agentic State Machine | `NOT_STARTED` | `docs/sprints/sprint-04-walkthrough.md` | — | Pending |
| **Sprint 5** | FastAPI Endpoints, Langfuse & Postgres Metrics | `NOT_STARTED` | `docs/sprints/sprint-05-walkthrough.md` | — | Pending |
| **Sprint 6** | Simple Vercel Frontend + `/admin` Dashboard | `NOT_STARTED` | `docs/sprints/sprint-06-walkthrough.md` | — | Pending |
| **Sprint 7** | Docker, GitHub Actions CI/CD & Cloud Deployment | `NOT_STARTED` | `docs/sprints/sprint-07-walkthrough.md` | — | Pending |
| **Sprint 8** | *(Phase 2)* Drop-In Knowledge Graph Adapter | `DEFERRED_PHASE_2` | `docs/sprints/sprint-08-walkthrough.md` | — | Deferred |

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
