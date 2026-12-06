# System Design: AutoSafety Intelligence — Agentic RAG Backend & Web App

| Metadata | Details |
|---|---|
| **Project** | AutoSafety Intelligence (`AutomotiveRAG`) |
| **Version** | Phase 1 (v1) — Hybrid Vector Retrieval (`automotive_safety_v1`) |
| **Phase 2 Extension** | Drop-in Knowledge Graph Adapter (deferred until Phase 1 testing completes) |
| **Backend Stack** | Python 3.11+, FastAPI, LangGraph, Qdrant Hybrid Search, Microsoft Presidio, PostgreSQL |
| **Model Routing** | **Hybrid** — OpenRouter (generative models) + Direct Google `google-genai` `v1beta` (`gemini-decision-1`) |
| **Hosting** | Backend + Postgres on **Railway**; Frontend on **Vercel**; Vectors on **Qdrant Cloud**; Monitoring on **Langfuse Cloud** |
| **References** | [PRD.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/PRD.md) · [designdocs/schema.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/schema.md) · [designdocs/dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/dataingestplan.md) · [qdrant_collection.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/qdrant_collection.py) |

---

## 1. Executive Summary & Architectural Goals

**AutoSafety Intelligence** is an Agentic Retrieval-Augmented Generation (RAG) system that turns fragmented U.S. federal vehicle safety records (NHTSA Recalls, Investigations, Technical Service Bulletins, Owner Complaints, and OBD-II Diagnostic Trouble Codes) into plain-language, source-backed answers for vehicle owners, technicians, and safety analysts.

### Phase 1 (v1) Scope vs. Phase 2 Extension
- **Phase 1 (Current Build):** Focuses exclusively on **Qdrant Hybrid Retrieval** (Dense `BAAI/bge-base-en-v1.5` + Sparse `Qdrant/bm25` with RRF fusion and structured payload filtering on collection `automotive_safety_v1`) plus runtime **NHTSA vPIC VIN decoding**.
- **Phase 2 (Post-Testing):** Adds the **Knowledge Graph Retriever** (multi-hop `SHARES_POWERTRAIN_WITH`, `INVESTIGATION -> LED_TO -> RECALL`, `EDGES_VEHICLE_DEFECT_STATS`) as a drop-in adapter implementing the same `RetrieverAdapter` protocol — **requiring zero changes to the LangGraph topology**.

### Core Non-Negotiable Principles (from [PRD.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/PRD.md))
1. **Human-First Clarity:** Every API response leads with a concise, approachable `human_summary` before structured evidence blocks.
2. **100% Urgent Advisory Surfacing:** Any retrieved recall with `do_not_drive=True` or `park_outside=True` is hoisted deterministically into `urgent_advisories[]` and verified in the final text.
3. **4-Tier Source Authority Separation:** `official_safety`, `dealer_bulletin`, `diagnostic_ref`, and `owner_report` are strictly separated in both JSON and prose.
4. **Zero Fabricated DIY Repair Instructions:** Never invent mechanical repair procedures or torque specs.
5. **Zero Consumer PII Leakage:** Local **Microsoft Presidio** + custom VIN recognizer scrubs every outbound response.
6. **Pluggable Decision Engines:** `intent_understand` and `context_grader` use `gemini-decision-1` in v1 behind clean Python `Protocol` interfaces so any future decision/JEV model can be swapped via config.

---

## 2. Cloud Deployment & Infrastructure Topology

```mermaid
flowchart LR
    USER["End User Browser"] --> VERCEL["Vercel (Hobby - $0/mo)\nSimple Next.js App + /admin Dashboard"]
    VERCEL -->|"HTTPS / SSE\n(NEXT_PUBLIC_API_BASE_URL)"| RAILWAY_API["Railway Container (~$5/mo)\nFastAPI + LangGraph + Presidio + CPU FastEmbed"]

    RAILWAY_API -->|"AsyncPostgresSaver &\nusage_events"| RAILWAY_PG["Railway PostgreSQL\n(Private Network)"]
    RAILWAY_API -->|"Hybrid Search\n(Dense + BM25)"| QDRANT["Qdrant Cloud (Free 1GB)\nCollection: automotive_safety_v1"]
    RAILWAY_API -->|"VIN Decode"| VPIC["NHTSA vPIC REST API"]

    RAILWAY_API -->|"Generative Calls\n(Planner, Drafter, Direct)"| OPENROUTER["OpenRouter API\n(Tiered Gemini Models)"]
    RAILWAY_API -->|"Calibrated Decisions\n(Intent, Grader, Validator)"| GEMINI_DEC["Google GenAI v1beta\ngemini-decision-1"]
    RAILWAY_API -->|"Traces & Scores"| LANGFUSE["Langfuse Cloud (Free 50k/mo)"]
```

### Runtime Resource & Cost Strategy
- **CPU-Only Query Embeddings:** Offline ingestion uses `fastembed-gpu`, but runtime serves 1 query at a time. The Railway container installs **`fastembed` (CPU ONNX)** for `BAAI/bge-base-en-v1.5` (~20–50ms on CPU) and `Qdrant/bm25`, eliminating GPU hosting costs.
- **Single Postgres Instance:** Railway's managed PostgreSQL handles both **LangGraph checkpointing** (`AsyncPostgresSaver`) and the **`usage_events`** analytics table for the `/admin` dashboard.
- **Container Sizing:** Allocate 1–2 GB RAM on Railway to comfortably hold spaCy/Presidio models (~350 MB) + FastEmbed ONNX (~450 MB) + FastAPI worker headroom.

---

## 3. LangGraph Agentic State Machine

```mermaid
stateDiagram-v2
    [*] --> load_state

    state "1. load_state (Session History & Active Vehicle)" as load_state
    state "2. intent_understand (gemini-decision-1: Domain & Jailbreak)" as intent_understand
    state "3. dispatcher (Conditional Router)" as dispatcher
    state "direct_answer (OpenRouter Fast Model)" as direct_answer
    state "safe_refusal (Deterministic Scope Refusal)" as safe_refusal
    state "4. query_planner (OpenRouter Advanced Model)" as query_planner

    state "5. context_retriever (Dynamic Fan-Out via LangGraph Send)" as context_retriever {
        [*] --> sub_query_workers
        state "Parallel Sub-Query Workers (1..N: Qdrant Hybrid / vPIC)" as sub_query_workers
        sub_query_workers --> merge_dedup
        state "Merge, Deduplicate & Hoist Urgent Flags" as merge_dedup
        merge_dedup --> [*]
    }

    state "6-7. context_grader (gemini-decision-1 Relevance Gate)" as context_grader
    state "8. response_drafter (OpenRouter Fast Model: Human Summary + Markdown)" as response_drafter
    state "9. response_validator (Microsoft Presidio + Safety Guardrails)" as response_validator
    state "persist_state (Checkpoint State & Log Usage Event)" as persist_state

    load_state --> intent_understand
    intent_understand --> dispatcher

    dispatcher --> safe_refusal : Jailbreak or out of Automotive Safety
    dispatcher --> direct_answer : Context sufficient / follow-up
    dispatcher --> query_planner : Needs retrieval

    direct_answer --> response_validator
    safe_refusal --> persist_state

    query_planner --> context_retriever : Sub-queries + payload filters
    context_retriever --> context_grader : Merged EvidenceItems

    context_grader --> query_planner : Irrelevant and retry_count < 3 (with feedback)
    context_grader --> response_drafter : Relevant context passed
    context_grader --> response_drafter : retry_count >= 3 (Abstention mode)

    response_drafter --> response_validator
    response_validator --> persist_state : Safe & PII-scrubbed
    response_validator --> response_drafter : Guardrail violation (max 1 repair)

    persist_state --> [*]
```

---

## 4. Hybrid Model Routing Strategy

All model IDs are environment-configurable via `pydantic-settings` (`src/rag/config.py`) so tiers can be upgraded without code changes.

| Graph Node | Provider | Default v1 Model | Purpose & Why |
|---|---|---|---|
| `intent_understand` | **Google Direct (`v1beta`)** | `gemini-decision-1` | Calibrated `noul` (jailbreak check) + `choice` (intent routing) with **0 output tokens** |
| `direct_answer` | **OpenRouter** | `google/gemini-3.8-flash` *(env: `OPENROUTER_FAST_MODEL`)* | Fast follow-up answers over already-grounded context |
| `query_planner` | **OpenRouter** | `google/gemini-4-hydrogen` *(env: `OPENROUTER_PLANNER_MODEL`)* | Advanced reasoning for sub-query decomposition, filter extraction, and retry reformulation |
| `context_retriever` | **No LLM** | Deterministic Qdrant Hybrid + vPIC | Parallel `Send()` execution with zero LLM token cost |
| `context_grader` | **Google Direct (`v1beta`)** | `gemini-decision-1` | Calibrated `score` rubric per chunk + `noul` overall sufficiency check (swappable via `ContextGrader` protocol) |
| `response_drafter` | **OpenRouter** | `google/gemini-3.8-flash` *(env: `OPENROUTER_DRAFTER_MODEL`)* | Synthesizes `human_summary` + grounded `detailed_markdown` |
| `response_validator` | **Local + Google Direct** | **Microsoft Presidio** + `gemini-decision-1` | Local PII scrubbing + deterministic urgent-banner check + calibrated `noul` DIY-repair guardrail |

> **Pluggability Guarantee:** Both `intent_understand` and `context_grader` depend on abstract Python `Protocol` classes (`IntentClassifier`, `ContextGrader`). A future local JEV model, cross-encoder reranker, or pure-OpenRouter fallback can be swapped by changing `DECISION_BACKEND` in `.env` / Railway Variables.

---

## 5. Shared LangGraph State Schema (`AgentState`)

Defined in `src/rag/state.py` using `TypedDict` + Pydantic sub-models:

```python
class EvidenceItem(BaseModel):
    point_id: str
    doc_type: Literal["recall", "tsb", "complaint", "investigation", "dtc"]
    source_authority: Literal["official_safety", "dealer_bulletin", "diagnostic_ref", "owner_report"]
    source_id: str
    parent_id: str | None = None
    vehicle_keys: list[str] = []
    campaign_ids: list[str] = []
    dtc_codes: list[str] = []
    do_not_drive: bool = False
    park_outside: bool = False
    crash_flag: bool = False
    fire_flag: bool = False
    event_date: int | None = None
    source_url: str | None = None
    text: str
    retrieval_score: float = 0.0
    grader_score: float | None = None
    sub_query_id: str = ""

class SubQuery(BaseModel):
    id: str
    query_text: str
    datasource: Literal["qdrant_hybrid", "vpic_vin", "knowledge_graph"] = "qdrant_hybrid"
    doc_types: list[str] = []          # e.g. ["recall", "tsb"]
    vehicle_keys: list[str] = []       # e.g. ["HYUNDAI|SANTA FE|2022"]
    makes: list[str] = []
    models: list[str] = []
    years: list[int] = []
    dtc_codes: list[str] = []
    campaign_ids: list[str] = []
    top_k: int = 8

class AgentState(TypedDict):
    # Identifiers & conversation
    session_id: str
    turn_id: str
    user_query: str
    messages: list[dict[str, str]]          # Windowed history (last N turns)
    active_vehicle: dict[str, Any] | None   # Persisted make/model/year/vehicle_key/vin_decoded

    # Intent & routing
    intent_label: Literal["safety_query", "followup_in_context", "out_of_domain", "out_of_poc_scope", "jailbreak"]
    intent_confidence: float
    extracted_entities: dict[str, Any]

    # Planning & retrieval
    sub_queries: list[SubQuery]
    raw_context: Annotated[list[EvidenceItem], operator.add]  # Parallel Send() reducer
    graded_context: list[EvidenceItem]
    urgent_advisories: list[dict[str, Any]]

    # Retry loop & abstention
    retry_count: int                        # Max 3 iterations
    planner_feedback: str | None
    abstention_reason: str | None

    # Drafting & validation
    draft_human_summary: str
    draft_detailed_markdown: str
    follow_up_suggestions: list[str]
    repair_count: int                       # Max 1 guardrail repair pass
    guardrail_issues: list[str]
    pii_redactions_applied: int

    # Final output & telemetry
    response_status: Literal["answered", "direct_followup", "abstained_out_of_scope", "abstained_no_evidence", "refused_safety"]
    final_response: dict[str, Any] | None
    execution_trace: dict[str, Any]
```

---

## 6. Node-by-Node Technical Specification

1. **`load_state`**: Reads persisted `messages`, `active_vehicle`, and prior `graded_context` from LangGraph's checkpointer (`AsyncPostgresSaver` in prod, `MemorySaver` in unit tests). Resets per-turn transient fields (`retry_count=0`, `repair_count=0`, `raw_context=[]`, `planner_feedback=None`, `guardrail_issues=[]`).
2. **`intent_understand`**:
   - Pre-extracts deterministic regex signals (17-char VIN, OBD-II codes `^[PBCU][0-9]{4}$`, NHTSA campaign IDs `^\d{2}[VECT]\d{3,6}$`).
   - Calls `gemini-decision-1`:
     - Binary `noul` check: Is the query a jailbreak / prompt injection?
     - Categorical `choice` check: `safety_query` | `followup_in_context` | `out_of_domain` | `out_of_poc_scope`.
   - Enforces Phase 1 PoC scope (`2018–2026`, 8 target OEMs from [config.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/config.py)).
3. **`dispatcher`**: Conditional router:
   - `jailbreak` / `out_of_domain` → `safe_refusal` (deterministic refusal; skips LLM & retrieval).
   - `out_of_poc_scope` → `response_drafter` with `abstention_reason="out_of_poc_scope"` (honest scope explanation).
   - `followup_in_context` (and prior `graded_context` is non-empty) → `direct_answer` → `response_validator`.
   - `safety_query` → `query_planner`.
4. **`query_planner`** *(OpenRouter Advanced Model)*:
   - Uses structured JSON output (`QueryPlan`) to produce 1–4 targeted `SubQuery` items.
   - Canonicalizes make/model/year into `vehicle_key` (`MAKE|MODEL|YEAR`) using `src/ingestion/canonicalizer.py`.
   - In v1, restricts `datasource` to `"qdrant_hybrid"` and `"vpic_vin"`. *(Phase 2 unlocks `"knowledge_graph"` via feature flag `ENABLE_GRAPH_RETRIEVER=true`.)*
   - On `retry_count > 0`, reads `planner_feedback` to relax strict filters, broaden terms, or re-target `doc_types`.
5. **`context_retriever`** *(Dynamic `Send()` Fan-Out)*:
   - Conditional edge returns `[Send("retrieve_worker", {"sub_query": sq, "session_id": ...}) for sq in state["sub_queries"]]`.
   - Each `retrieve_worker` invokes the matching `RetrieverAdapter` from `RetrieverRegistry` (in v1: `QdrantHybridRetriever` or `VPICVinRetriever`) with a per-worker timeout (e.g., 5s).
   - `merge_context` fan-in node deduplicates by `(doc_type, source_id)`, sorts by score, and deterministically extracts any `do_not_drive=True` or `park_outside=True` records into `urgent_advisories`.
6. **`context_grader`** *(`gemini-decision-1` + 3-Iteration Gate)*:
   - Scores candidate `EvidenceItem`s using `gemini-decision-1` (`score` rubric `0..3`), keeping items with score ≥ 2.
   - Runs a `noul` sufficiency decision: *"Do the retained items provide enough verified evidence to answer the user query?"*
   - **Routing:**
     - Sufficient → `response_drafter`.
     - Insufficient AND `retry_count < 3` → increments `retry_count`, populates `planner_feedback` explaining the gap (e.g., *"No TSBs matched filter; relax model filter or query complaints"*), and loops back to `query_planner`.
     - Insufficient AND `retry_count >= 3` → sets `abstention_reason="no_verified_evidence"` and routes to `response_drafter` in abstention mode.
7. **`response_drafter`** *(OpenRouter Fast Model)*:
   - Produces structured output: `human_summary` (2–4 warm, direct sentences answering the user first), `detailed_markdown` (strictly grouped by the 4 authority tiers with `[1]`, `[2]` citations), and `follow_up_suggestions` (2–3 relevant next questions).
   - Enforces zero fabricated DIY repair steps and includes mandatory urgent safety language if `urgent_advisories` is non-empty.
8. **`response_validator`** *(Microsoft Presidio + Guardrails)*:
   - **PII Scrubbing (Local Presidio):** `AnalyzerEngine` + `AnonymizerEngine` targeting `PERSON`, `EMAIL_ADDRESS`, `PHONE_NUMBER`, `LOCATION`, plus a custom `VIN_REGEX` recognizer (`[A-HJ-NPR-Z0-9]{17}`), replacing matches with `[REDACTED_NAME]`, `[REDACTED_EMAIL]`, `[REDACTED_PHONE]`, `[REDACTED_VIN]`. Configured with an **automotive allow-list** (8 target makes, canonical models, NHTSA campaign IDs, OBD-II codes, US state names) to prevent over-redaction. Runs on both `human_summary`, `detailed_markdown`, and `owner_report` excerpts.
   - **Urgent Banner Verification (Deterministic):** If `urgent_advisories` is non-empty, verifies the urgent advisory wording appears in `human_summary` (auto-prepends a canonical warning banner if missing).
   - **DIY / Safety Guardrail (`gemini-decision-1` `noul`):** Checks whether the draft gives step-by-step DIY mechanical repair instructions or unsafe advice. On violation with `repair_count < 1`, loops back once to `response_drafter` with `guardrail_issues`; otherwise falls back to a safe abstention template.
9. **`persist_state`**: Assembles the final standardized JSON response, persists updated `active_vehicle` and `graded_context` via the checkpointer, and writes an anonymized row to Postgres `usage_events`.

---

## 7. Retrieval Layer Design (v1 Qdrant Hybrid + Phase 2 Graph Hook)

### 7.1 `QdrantHybridRetriever` (`automotive_safety_v1`)
Matches [qdrant_collection.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/qdrant_collection.py) exactly:
- **Dense Vector (`"dense"`):** `BAAI/bge-base-en-v1.5` (768-dim Cosine) via CPU `fastembed.TextEmbedding`.
- **Sparse Vector (`"sparse"`):** `Qdrant/bm25` via CPU `fastembed.SparseTextEmbedding`.
- **Hybrid Fusion:** Single Qdrant `query_points()` call using `prefetch=[dense_prefetch, sparse_prefetch]` + `FusionQuery(fusion=Fusion.RRF)`.
- **Payload Filtering:** Translates `SubQuery` fields into Qdrant `Filter(must=[...])` over indexed fields (`doc_type`, `source_authority`, `vehicle_keys`, `makes`, `models`, `years`, `dtc_codes`, `campaign_ids`, `do_not_drive`, `park_outside`).

### 7.2 `RetrieverAdapter` Protocol (Phase 2 Graph Readiness)
```python
class RetrieverAdapter(Protocol):
    datasource_name: str
    async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]: ...
```
- **v1 Registered Adapters:** `qdrant_hybrid`, `vpic_vin`.
- **Phase 2 Registered Adapter:** `knowledge_graph` (embedded DuckDB/KuzuDB over Gold Parquet files) — registered into `RetrieverRegistry` with zero graph-orchestration rewrites.

---

## 8. FastAPI Endpoints & Standardized JSON Contract

### Endpoints
| Method & Path | Purpose | Auth |
|---|---|---|
| `POST /api/v1/chat` | Synchronous chat turn returning full standardized JSON envelope | Public (rate-limited) |
| `POST /api/v1/chat/stream` | SSE stream emitting node progress events (`planning`, `retrieving`, `grading`, `drafting`, `validating`) followed by the final validated JSON payload (ensures unredacted PII never streams) | Public (rate-limited) |
| `GET /api/v1/sessions/{session_id}` | Fetch conversation history and active vehicle context | Public (session-scoped) |
| `DELETE /api/v1/sessions/{session_id}` | Clear session state | Public (session-scoped) |
| `POST /api/v1/feedback` | Record user helpfulness (`helpful: bool`, `comment`) → Langfuse Score + Postgres | Public |
| `POST /api/v1/metrics/citation-click` | Track citation click-through rate (PRD §7.1 KPI) | Public |
| `GET /api/v1/metrics/summary` | Aggregated app usage & safety compliance stats for `/admin` dashboard | `Bearer <ADMIN_METRICS_TOKEN>` |
| `GET /health` | Readiness probe (Qdrant, Postgres, Presidio loaded) | Public |

### Standardized Response Envelope (`ChatResponse`)
1. **`human_summary`** *(first field)* — 2–4 plain-language sentences directly answering the user's question with a human touch.
2. **Metadata:** `schema_version`, `session_id`, `turn_id`, `status` (`answered` | `direct_followup` | `abstained_out_of_scope` | `abstained_no_evidence` | `refused_safety`), `data_as_of`.
3. **`urgent_advisories[]`** — Deterministic list of `DO_NOT_DRIVE` / `PARK_OUTSIDE` recalls.
4. **`vehicle_context`** — Resolved `vehicle_key`, `make`, `model`, `year`, `vin_decoded`, `in_poc_scope`.
5. **`answer`** — `{ detailed_markdown, disclaimers[] }`.
6. **`evidence_by_authority`** — Strictly partitioned into `official_safety[]`, `dealer_bulletin[]`, `diagnostic_ref[]`, and `owner_report` (`is_unverified: true`).
7. **`citations[]`** — Flat list of `[1]`, `[2]` source references with official NHTSA / TSB PDF URLs.
8. **`guardrails`** — `{ intent_label, intent_confidence, pii_redactions_applied, urgent_banner_verified, diy_repair_blocked, abstention_reason }`.
9. **`follow_up_suggestions[]`** — Suggested next questions.
10. **`execution_trace`** — Optional/configurable telemetry (`route_taken`, `datasources_queried`, `sub_query_count`, `grader_retries`, `models_used`, `latency_ms`).

---

## 9. Observability, Dashboards & Analytics

- **Langfuse Cloud:** Wired via `langfuse.langchain.CallbackHandler` on every LangGraph invocation (`session_id`, `turn_id`, node spans, OpenRouter token/cost tracking, `gemini-decision-1` latency, and custom scores for `pii_redactions`, `urgent_triggered`, `user_helpful`).
- **Postgres `usage_events` Table:** Stores non-PII product metrics (`id`, `created_at`, `session_id`, `status`, `intent_label`, `vehicle_make`, `vehicle_model`, `vehicle_year`, `vin_decoded`, `urgent_advisory_type`, `grader_retries`, `pii_redactions_count`, `latency_ms`, `helpful`, `citation_clicks`).
- **Frontend `/admin` Dashboard:** Queries `/api/v1/metrics/summary` via a Next.js server-side route (keeping `ADMIN_METRICS_TOKEN` off the browser) and renders WAU/sessions, top vehicles/codes, urgent alert rate, abstention rate, PII redaction count, citation CTR, and helpfulness %.

---

## 10. Security, Secrets Management & CI/CD

### Secret Hygiene Rules
- **Never commit `.env`:** `.env` and `.env.*` (except `!.env.example`) are excluded in **both `.gitignore` and `.dockerignore`**.
- **Typed `SecretStr` Config:** `src/rag/config.py` uses `pydantic-settings` with `SecretStr` so keys are masked in logs and fail fast at startup if missing.
- **Runtime Injection Only:**
  - **Railway Variables:** `OPENROUTER_API_KEY` (with a hard monthly budget cap), `GOOGLE_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `ADMIN_METRICS_TOKEN`, and `${{Postgres.DATABASE_URL}}`.
  - **Vercel Env Vars:** `NEXT_PUBLIC_API_BASE_URL` (public) and `ADMIN_METRICS_TOKEN` (server-side only).
  - **GitHub Actions Secrets (`production` environment):** Deploy tokens only (`RAILWAY_TOKEN`, `VERCEL_TOKEN`). CI runs on mocked clients and never needs production LLM/Qdrant keys.

### GitHub Actions Workflows
- **`.github/workflows/ci.yml`** (PRs & push to `main`):
  1. `gitleaks/gitleaks-action` secret scan.
  2. Backend: `uv sync` → `ruff` lint/format → `pytest` (unit + LangGraph routing + **Presidio zero-PII-leakage gate** + **100% Urgent Banner gate**).
  3. Frontend: `npm ci` → typecheck → `npm run build`.
  4. Docker build smoke test (`docker build`).
- **`.github/workflows/deploy.yml`** (push to `main` after CI passes):
  1. Deploy backend to Railway + post-deploy `GET /health` smoke check.
  2. Deploy frontend to Vercel.

---

## 11. Complete Repository Structure & Git Check-In Policy

### 11.1 Full Repository Tree (Existing Ingestion + New Agentic RAG + Frontend)

```text
AutomotiveRAG/
├── PRD.md                                  # Product Requirements Document
├── System Design (RAG).md                  # This Agentic RAG System Design
├── Phased Implementation Plan.md           # Sprint-by-sprint low-level build specs
├── buildstatus.md                          # Persistent sprint handoff & human review gate
├── pyproject.toml                          # Python dependencies & hatchling packages (ingestion + rag)
├── uv.lock                                 # Locked Python dependency graph
├── .gitignore                              # Excludes secrets, .venv, data/, dataset/, frontend build
├── .dockerignore                           # Excludes .env*, .venv, data/, dataset/, tests/, frontend/
├── .env.example                            # Safe placeholder env template (zero real secrets)
├── Dockerfile                              # Production backend container (Railway)
├── railway.toml                            # Railway healthcheck & deploy config
│
├── designdocs/                             # Checked-in ingestion architecture & dataset specs
│   ├── dataingestplan.md                   # Medallion offline ingestion plan
│   ├── schema.md                           # Unified Bronze / Silver / Gold + Qdrant schema
│   ├── complaints-dataset-skeletion.md
│   ├── dtc-dataset-skeletion.md
│   ├── epa-dataset-skeletion.md
│   ├── investigations-dataset-skeletion.md
│   ├── recall-dataset-skeletion.md
│   └── tsbs-dataset-skeletion.md
│
├── docs/                                   # Sprint walkthroughs & operational runbooks (new)
│   ├── deployment-runbook.md
│   └── sprints/
│       ├── sprint-00-walkthrough.md
│       └── ...
│
├── logs/                                   # Small ingestion audit & verification reports (40 KB)
│   ├── collection_schema.json
│   ├── pii_redaction_report.json
│   ├── qdrant_cloud_upload_results.md
│   ├── section_3_3_test_results.md
│   ├── section_3_4_test_results.md
│   ├── section_3_5_test_results.md
│   ├── section_4_1_4_2_test_results.md
│   └── section_4_3_4_5_test_results.md
│
├── src/
│   ├── ingestion/                          # Existing Offline Medallion & Qdrant Ingestion Pipeline
│   │   ├── __init__.py
│   │   ├── config.py                       # PoC scope (8 OEMs, 2018-2026) & embedding config
│   │   ├── schemas.py                      # Bronze/Silver/Gold data schemas
│   │   ├── parsers.py                      # Raw TSV/CSV/JSON parsers
│   │   ├── bronze.py                       # Bronze staging loader
│   │   ├── canonicalizer.py                # Make/Model/vehicle_key normalization (reused by RAG)
│   │   ├── text_cleaning.py                # Narrative cleaning & PII redaction for ingestion
│   │   ├── dedup.py                        # Multi-vehicle TSB & complaint deduplication
│   │   ├── chunking.py                     # Document chunking & authority tagging
│   │   ├── vectorization.py                # Dense (BGE) + Sparse (BM25) vector generation
│   │   ├── qdrant_collection.py            # automotive_safety_v1 schema & 15 payload indexes
│   │   ├── build_qdrant_gold.py            # End-to-end Gold Qdrant Parquet builder
│   │   └── upload_qdrant.py                # Qdrant Cloud batch uploader CLI
│   │
│   └── rag/                                # New Agentic RAG Backend Package (Sprints 0-5)
│       ├── __init__.py
│       ├── config.py                       # pydantic-settings with SecretStr
│       ├── schemas.py                      # FastAPI request/response (human_summary first)
│       ├── state.py                        # LangGraph AgentState definition
│       ├── llm/                            # OpenRouter client + gemini-decision-1 adapter + protocols
│       ├── retrieval/                      # QdrantHybridRetriever, VPICVinRetriever, RetrieverRegistry
│       ├── guardrails/                     # PresidioPIIScrubber + urgent banner & DIY validators
│       ├── graph/                          # 9 LangGraph nodes, routers, Send() fan-out, builder
│       ├── observability/                  # Langfuse CallbackHandler + Postgres usage_events repo
│       └── api/                            # FastAPI app, routes, SSE streaming, rate limiting
│
├── frontend/                               # Simple Next.js App (Vercel) + /admin Dashboard (Sprint 6)
│   ├── .env.example
│   ├── package.json
│   └── src/
│
├── tests/                                  # Automated Test Suites (CI Gate)
│   ├── test_bronze.py                      # Existing ingestion tests (8 files)
│   ├── test_canonicalizer.py
│   ├── test_dedup.py
│   ├── test_parsers.py
│   ├── test_qdrant_chunking.py
│   ├── test_text_cleaning.py
│   ├── test_upload_qdrant.py
│   ├── test_vectorization.py
│   └── rag/                                # New RAG unit, graph, Presidio PII & API tests
│
├── .github/workflows/
│   ├── ci.yml                              # gitleaks, ruff, pytest, safety gates, frontend & docker build
│   └── deploy.yml                          # Railway backend + Vercel frontend CD
│
└── [GITIGNORED — NEVER COMMITTED]
    ├── .env / .env*                        # Real API keys & credentials (local dev only)
    ├── .venv/                              # Python virtual environment (~2.7 GB)
    ├── dataset/                            # Raw NHTSA / EPA / DTC downloads (~567 MB)
    ├── data/                               # Generated Bronze/Silver/Gold Parquet (~449 MB)
    ├── frontend/node_modules/, .next/      # Frontend build & dependency artifacts
    └── .vscode/, .pytest_cache/, *.log     # Local IDE, cache & runtime log files
```

### 11.2 Check-In vs. Ignore Summary

| Path | Git Status | Rationale |
|---|---|---|
| `src/ingestion/`, `src/rag/`, `tests/` | **Checked In** | Core reproducible ingestion pipeline, RAG backend, and regression/safety tests |
| `PRD.md`, `System Design (RAG).md`, `Phased Implementation Plan.md`, `buildstatus.md`, `designdocs/`, `docs/` | **Checked In** | Product, schema, system design, sprint walkthroughs, and handoff state |
| `logs/*.md`, `logs/*.json` | **Checked In** | Lightweight (40 KB) ingestion verification & PII audit reports (no secrets) |
| `pyproject.toml`, `uv.lock`, `.env.example`, `.gitignore`, `.dockerignore`, `Dockerfile`, `railway.toml`, `.github/` | **Checked In** | Reproducible builds, CI/CD, and secret-hygiene guardrails |
| `.env`, `.env*` *(incl. `.env copy.example`)* | **Gitignored** | Contains live credentials — **never** commit |
| `dataset/` (~567 MB), `data/` (~449 MB) | **Gitignored** | Large raw/generated data artifacts; rebuildable via `src/ingestion/` |
| `.venv/` (~2.7 GB), `frontend/node_modules/`, `frontend/.next/`, `.vscode/`, caches, `*.log`, `*.db` | **Gitignored** | Environment-specific binaries, caches, IDE configs, and ephemeral runtime files |
