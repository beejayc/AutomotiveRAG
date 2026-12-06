# Phased Implementation Plan — AutoSafety Intelligence (Agentic RAG)

> **System Blueprint:** [System Design (RAG).md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/System Design (RAG).md)  
> **Live Handoff State:** [buildstatus.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/buildstatus.md)  
> **Product Requirements:** [PRD.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/PRD.md)  
> **Data Schema:** [schema.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/schema.md)

---

## 1. Mandatory Sprint Execution Protocol (Read Before Every Sprint)

Every sprint is designed so **any coding agent (including smaller/lower-tier models)** can execute it deterministically without making architectural guesses. Every agent executing a sprint **MUST** follow these 6 steps in exact order:

1. **Read Handoff State First:** Read [buildstatus.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/buildstatus.md) and verify that the **previous sprint's status is `APPROVED_BY_HUMAN`**. If it is still `AWAITING_HUMAN_REVIEW` or `IN_PROGRESS`, **STOP** and ask the human reviewer before writing code.
2. **Implement Strictly Within Scope:** Create/modify ONLY the files listed in the current sprint's specification. Do not prematurely build future sprint features or refactor unrelated modules.
3. **Run All Tests & Checks:** Run the exact verification commands listed in the sprint (both new sprint tests and existing regression tests). Fix any failures until 100% pass.
4. **Write the Sprint Walkthrough:** Create `docs/sprints/sprint-XX-walkthrough.md` using the template in Section 2 below — written in plain, easy-to-follow English explaining what was built, how the pieces connect, and how to test/verify it manually.
5. **Update `buildstatus.md`:** Record files created/modified, exact test pass counts, any caveats/gotchas for the next sprint, link to the walkthrough markdown, and set the sprint status to **`AWAITING_HUMAN_REVIEW`**.
6. **STOP for Human Review:** Present a brief summary + link to `docs/sprints/sprint-XX-walkthrough.md` and `buildstatus.md`, and **wait for explicit human sign-off** before starting the next sprint.

---

## 2. Sprint Walkthrough Markdown Template (`docs/sprints/sprint-XX-walkthrough.md`)

Every sprint produces a short, reader-friendly walkthrough file with these exact sections:
```markdown
# Sprint XX Walkthrough — <Sprint Title>

## What Was Built (Plain English)
- 3–5 bullet points summarizing the new capabilities in non-jargon language.

## Files Created / Modified
- Clickable paths with a 1-line purpose per file.

## How It Works (Quick Flow)
- Brief explanation (or mini Mermaid diagram) of how data moves through the new code.

## Verification & Test Results
- Exact commands run and pass/fail summary.

## How You Can Review / Test It Locally
- 1–2 copy-pasteable commands or curl/UI steps for the human reviewer.

## Ready for Next Sprint?
- Checklist of acceptance criteria met + any open notes for Sprint XX+1.
```

---

## 3. Phase 1 Sprint Roadmap (v1 — Qdrant Hybrid Retrieval)

| Sprint | Title | Core Deliverable | Gate |
|---|---|---|---|
| **Sprint 0** | Foundation, Config, Schemas & Security Hygiene | `src/rag/config.py`, `schemas.py`, `state.py`, `.dockerignore`, `.env.example` | Human Review |
| **Sprint 1** | Hybrid LLM & `gemini-decision-1` Client Layer | OpenRouter factory + `gemini-decision-1` adapter + pluggable Protocols + mocks | Human Review |
| **Sprint 2** | Qdrant Hybrid Retriever & vPIC VIN Client | `QdrantHybridRetriever` (`automotive_safety_v1`), `VPICVinRetriever`, `RetrieverRegistry` | Human Review |
| **Sprint 3** | Microsoft Presidio PII Scrubber & Safety Guardrails | `PresidioPIIScrubber` (with automotive allow-list + VIN regex) + urgent banner & DIY checks | Human Review |
| **Sprint 4** | LangGraph 9-Node Agentic State Machine | All 9 nodes, `Send()` fan-out, 3-retry grader loop, checkpointer, end-to-end graph tests | Human Review |
| **Sprint 5** | FastAPI Endpoints, Langfuse & Postgres Metrics | `/chat`, `/chat/stream` (SSE), `/sessions`, `/feedback`, `/metrics/summary`, `/health` | Human Review |
| **Sprint 6** | Simple Vercel Frontend + `/admin` Dashboard | Next.js chat UI (`human_summary`, urgent banner, 4-tier cards, citations) + `/admin` stats | Human Review |
| **Sprint 7** | Docker, GitHub Actions CI/CD & Cloud Deployment | `Dockerfile`, `ci.yml` (`gitleaks` + safety gates), `deploy.yml`, Railway + Vercel live smoke | Human Review |
| *(Phase 2)* | **Sprint 8 (Deferred):** Knowledge Graph Drop-In | Embedded DuckDB/KuzuDB `GraphRetriever` registered into `RetrieverRegistry` | Post-v1 Testing |

---

## 4. Detailed Sprint Specifications

---

### Sprint 0: Foundation, Typed Config, Schemas & Security Hygiene

**Goal:** Establish the `src/rag/` package, fail-fast `pydantic-settings` config (`SecretStr`), all Pydantic data contracts (`ChatResponse` with `human_summary` first, `EvidenceItem`, `SubQuery`, `AgentState`), and repo secret hygiene.

#### Exact Files to Create / Modify
1. **Modify** `pyproject.toml`:
   - Add `src/rag` to `[tool.hatch.build.targets.wheel] packages = ["src/ingestion", "src/rag"]`.
   - Add runtime dependencies: `fastapi>=0.115.0`, `uvicorn[standard]>=0.32.0`, `pydantic>=2.9.0`, `pydantic-settings>=2.6.0`, `httpx>=0.27.0`, `langgraph>=0.2.50`, `langgraph-checkpoint-postgres>=2.0.0`, `langchain-openai>=0.2.10`, `google-genai>=3.5.0`, `langfuse>=2.50.0`, `presidio-analyzer>=2.2.355`, `presidio-anonymizer>=2.2.355`, `psycopg[binary,pool]>=3.2.0`, `slowapi>=0.1.9`.
   - Note: Keep `fastembed` CPU support clean in Docker/runtime (do not break existing `src/ingestion` tests).
2. **Create** `.env.example` (clean replacement/template with empty placeholders for `OPENROUTER_API_KEY`, `GOOGLE_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`, `DATABASE_URL`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`, `ADMIN_METRICS_TOKEN`, `OPENROUTER_PLANNER_MODEL`, `OPENROUTER_DRAFTER_MODEL`, `OPENROUTER_FAST_MODEL`, `DECISION_MODEL`, `ENABLE_GRAPH_RETRIEVER=false`, `EXPOSE_EXECUTION_TRACE=true`).
3. **Create** `.dockerignore` (exclude `.env`, `.env.*`, `!.env.example`, `.git`, `.venv`, `dataset/`, `data/`, `logs/`, `tests/`, `frontend/`, `__pycache__`).
4. **Verify** `.gitignore` excludes `.env`, `.env.*`, `!.env.example`.
5. **Create** `src/rag/__init__.py`.
6. **Create** `src/rag/config.py`:
   - Class `RagSettings(BaseSettings)` with `model_config = SettingsConfigDict(env_file=".env", extra="ignore")`.
   - All API keys typed as `SecretStr | None` (with a `validate_production_secrets()` method that fails fast when `APP_ENV == "production"`).
   - Default model strings: `openrouter_base_url = "https://openrouter.ai/api/v1"`, `openrouter_planner_model = "google/gemini-2.5-pro"`, `openrouter_drafter_model = "google/gemini-2.5-flash"`, `openrouter_fast_model = "google/gemini-2.5-flash-lite"`, `decision_model = "gemini-decision-1"`.
   - Constants imported from `src/ingestion/config.py` (`TARGET_OEMS`, `MODEL_YEAR_MIN`, `MODEL_YEAR_MAX`) and `src/ingestion/qdrant_collection.py` (`COLLECTION_NAME`, `DOC_TYPE_AUTHORITY_MAP`).
7. **Create** `src/rag/schemas.py`:
   - Pydantic models: `ChatRequest`, `ChatResponse` (**`human_summary: str` MUST be the first field**), `UrgentAdvisory`, `VehicleContext`, `AnswerBody`, `EvidenceItem`, `EvidenceByAuthority`, `CitationItem`, `GuardrailReport`, `ExecutionTrace`, `SubQuery`, `QueryPlan`, `FeedbackRequest`, `CitationClickRequest`, `MetricsSummaryResponse`.
8. **Create** `src/rag/state.py`:
   - `AgentState(TypedDict)` matching [System Design (RAG).md §5](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/System Design (RAG).md#L101-L162) with `raw_context: Annotated[list[EvidenceItem], operator.add]`.
9. **Create** `tests/rag/test_config_and_schemas.py`:
   - Verify `SecretStr` masks secrets in `repr()` / `str()`.
   - Verify `ChatResponse.model_dump()` outputs `"human_summary"` as the first key.
   - Verify `EvidenceItem` rejects invalid `doc_type` or `source_authority`.
   - Verify `.dockerignore` and `.gitignore` both block `.env`.

#### Verification Commands
```bash
uv run pytest tests/rag/test_config_and_schemas.py -v
uv run pytest tests/ -v
```

#### Acceptance Criteria & Human Review Gate
- All new and existing tests pass.
- `docs/sprints/sprint-00-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 1: Hybrid Model Clients & Pluggable Decision Interfaces

**Goal:** Build the OpenRouter generative LLM factory (tiered models) and the direct `google-genai` `v1beta` `gemini-decision-1` adapter behind clean `Protocol` interfaces, plus deterministic mock implementations for offline CI testing.

#### Exact Files to Create
1. `src/rag/llm/__init__.py`
2. `src/rag/llm/protocols.py`:
   - `IntentResult(BaseModel)`: `intent_label`, `is_jailbreak: bool`, `confidence: float`, `rationale: str = ""`.
   - `ChunkGrade(BaseModel)`: `point_id: str`, `score: int` (`0..3`), `confidence: float`.
   - `SufficiencyResult(BaseModel)`: `is_sufficient: bool`, `confidence: float`, `feedback: str | None = None`.
   - `SafetyCheckResult(BaseModel)`: `is_safe: bool`, `has_diy_repair: bool`, `confidence: float`, `reason: str | None = None`.
   - Protocols: `IntentClassifier`, `ContextGrader`, `SafetyDecisionChecker`.
3. `src/rag/llm/openrouter_client.py`:
   - Factory `build_openrouter_llm(settings: RagSettings, tier: Literal["planner", "drafter", "fast"]) -> ChatOpenAI` using `base_url=settings.openrouter_base_url`, `api_key=settings.openrouter_api_key.get_secret_value()`, and OpenRouter headers (`HTTP-Referer`, `X-Title: AutoSafety Intelligence`).
   - Helper `invoke_structured(llm, schema_cls, system_prompt, user_prompt)` with clean error wrapping.
4. `src/rag/llm/gemini_decision.py`:
   - Class `GeminiDecisionEngine` implementing `IntentClassifier`, `ContextGrader`, and `SafetyDecisionChecker`.
   - Uses `google.genai.Client(api_key=..., http_options={"api_version": "v1beta"})` calling `client.decisions.create(model=settings.decision_model, ...)` with:
     - `noul` (yes/no) for jailbreak detection, context sufficiency, and DIY repair check.
     - `choice` for intent routing (`safety_query`, `followup_in_context`, `out_of_domain`, `out_of_poc_scope`).
     - `score` (rubric `0..3`) for per-chunk relevance grading.
   - Includes a clean async wrapper (`asyncio.to_thread` if SDK call is sync) and configurable probability thresholds (`jailbreak_threshold=0.5`, `min_chunk_score=2`, `sufficiency_threshold=0.55`).
5. `src/rag/llm/factory.py`:
   - `create_decision_engine(settings: RagSettings)` returning `GeminiDecisionEngine` (or a mock when `DECISION_BACKEND="mock"`).
6. `tests/rag/test_llm_clients.py`:
   - Unit tests mocking `ChatOpenAI` and `google.genai.Client` verifying:
     - Planner tier resolves `openrouter_planner_model`; drafter resolves `openrouter_drafter_model`.
     - `GeminiDecisionEngine` correctly parses `noul`, `choice`, and `score` responses and handles low-confidence / threshold edge cases.

#### Verification Commands
```bash
uv run pytest tests/rag/test_llm_clients.py -v
```

#### Acceptance Criteria & Human Review Gate
- Zero live API calls required during `pytest`.
- `docs/sprints/sprint-01-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 2: Hybrid Retrieval Layer (`automotive_safety_v1`) & vPIC VIN Decoder

**Goal:** Implement the v1 Qdrant Hybrid Retriever (dense + BM25 sparse + RRF + payload filters), runtime NHTSA vPIC VIN decoder, and the extensible `RetrieverRegistry` (ready for Phase 2 Graph).

#### Exact Files to Create
1. `src/rag/retrieval/__init__.py`
2. `src/rag/retrieval/base.py`:
   - `RetrieverAdapter(Protocol)` (`datasource_name: str`, `async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]`).
   - `RetrieverRegistry` class (`register(adapter)`, `get(name)`, `available_datasources()`).
3. `src/rag/retrieval/qdrant_hybrid.py`:
   - `QueryEmbedder` class using CPU `fastembed.TextEmbedding("BAAI/bge-base-en-v1.5")` and `fastembed.SparseTextEmbedding("Qdrant/bm25")` (lazy-loaded singleton so unit tests can inject a mock embedder).
   - `build_qdrant_filter(sub_query: SubQuery) -> models.Filter | None` mapping `doc_types`, `vehicle_keys`, `makes`, `models`, `years`, `dtc_codes`, `campaign_ids` to `MatchAny` conditions matching [qdrant_collection.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/qdrant_collection.py).
   - `QdrantHybridRetriever` implementing `RetrieverAdapter` (`datasource_name = "qdrant_hybrid"`):
     - Executes `client.query_points(collection_name=COLLECTION_NAME, prefetch=[dense, sparse], query=FusionQuery(fusion=Fusion.RRF), query_filter=..., limit=sub_query.top_k, with_payload=True)`.
     - Converts Qdrant `ScoredPoint`s into typed `EvidenceItem` objects.
4. `src/rag/retrieval/vpic_vin.py`:
   - `VPICVinRetriever` implementing `RetrieverAdapter` (`datasource_name = "vpic_vin"`):
     - Validates 17-char VIN regex (`^[A-HJ-NPR-Z0-9]{17}$`).
     - Calls `https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}?format=json` via `httpx.AsyncClient(timeout=5.0)`.
     - Canonicalizes decoded Make/Model/Year using `src/ingestion/canonicalizer.py` into `vehicle_key` and checks PoC scope (`TARGET_OEMS`, `2018–2026`).
5. `tests/rag/test_retrieval.py`:
   - Tests `build_qdrant_filter` for single/multi filters and empty filters.
   - Tests `QdrantHybridRetriever` with mocked `QdrantClient` and mock `QueryEmbedder` verifying RRF prefetch structure and `EvidenceItem` mapping (including `do_not_drive` / `park_outside` preservation).
   - Tests `VPICVinRetriever` with mocked `httpx` responses for: valid in-scope VIN, valid out-of-scope VIN (e.g., 2015 BMW), invalid VIN, and HTTP timeout fallback.
   - Tests `RetrieverRegistry` registration and lookup.

#### Verification Commands
```bash
uv run pytest tests/rag/test_retrieval.py -v
```

#### Acceptance Criteria & Human Review Gate
- All filter, hybrid search, and VIN tests pass offline.
- `docs/sprints/sprint-02-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 3: Microsoft Presidio PII Scrubber & Safety Guardrails

**Goal:** Implement the deterministic local PII scrubbing pipeline (Microsoft Presidio + custom VIN recognizer + automotive allow-list) and safety guardrails (urgent advisory banner verifier + DIY repair blocker), backed by mandatory PRD release-gate tests.

#### Exact Files to Create
1. `src/rag/guardrails/__init__.py`
2. `src/rag/guardrails/pii_scrubber.py`:
   - `PresidioPIIScrubber` class:
     - Initializes `AnalyzerEngine` and `AnonymizerEngine` with a custom `PatternRecognizer` for 17-character VINs (`[A-HJ-NPR-Z0-9]{17}`).
     - Configures operator replacements matching [PRD.md §6.5](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/PRD.md#L162-L166): `PERSON -> [REDACTED_NAME]`, `EMAIL_ADDRESS -> [REDACTED_EMAIL]`, `PHONE_NUMBER -> [REDACTED_PHONE]`, `US_VIN -> [REDACTED_VIN]`, `LOCATION` (street-level) `-> [REDACTED_ADDRESS]`.
     - Maintains an **automotive allow-list** (`TARGET_OEMS`, common model names like `Ford`, `Lincoln`, `Santa Fe`, `Civic`, `Camry`, `Outback`, `Model 3`, NHTSA campaign IDs, OBD-II codes, and 50 US state names/abbreviations) so automotive terms are **never** falsely redacted.
     - Method `scrub(text: str) -> tuple[str, int]` returning `(scrubbed_text, redaction_count)`.
3. `src/rag/guardrails/safety_validator.py`:
   - `verify_urgent_advisory_banner(human_summary: str, urgent_advisories: list[UrgentAdvisory]) -> tuple[str, bool]`:
     - If `urgent_advisories` is non-empty and `human_summary` does not mention `Do Not Drive` / `Park Outside` + campaign ID, deterministically prepends a canonical safety banner and returns `(updated_summary, True)`.
   - `ResponseGuardrailPipeline` combining:
     1. `PresidioPIIScrubber` over `human_summary`, `detailed_markdown`, and owner complaint excerpts.
     2. `verify_urgent_advisory_banner`.
     3. `SafetyDecisionChecker` (`gemini-decision-1` `noul` check) for fabricated DIY mechanical repair instructions.
4. `tests/rag/test_guardrails.py`:
   - **Zero-PII-Leakage Gate Suite:** 10+ adversarial test cases with personal names, emails, phone numbers, street addresses, and 17-char VINs → asserts **0 raw leaks**.
   - **No-Over-Redaction Suite:** Verifies `"2022 Ford F-150"`, `"Hyundai Santa Fe"`, `"Recall 23V-651"`, `"P0301"`, `"California"` remain intact.
   - **100% Urgent Banner Suite:** Verifies missing `DO_NOT_DRIVE` / `PARK_OUTSIDE` banners are auto-prepended.
   - **DIY Repair Guardrail Suite:** Verifies mocked `SafetyDecisionChecker` flagging DIY steps triggers `diy_repair_blocked=True`.

#### Verification Commands
```bash
uv run pytest tests/rag/test_guardrails.py -v
```

#### Acceptance Criteria & Human Review Gate
- 0 PII leaks and 0 false automotive redactions across all test cases.
- `docs/sprints/sprint-03-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 4: LangGraph 9-Node Agentic State Machine

**Goal:** Wire all 9 LangGraph nodes, conditional edges, dynamic `Send()` sub-query fan-out, the 3-iteration `context_grader -> query_planner` feedback loop, response validation repair loop, and checkpointer persistence.

#### Exact Files to Create
1. `src/rag/graph/__init__.py`
2. `src/rag/graph/prompts.py` — Clean, versioned system prompts for `query_planner`, `direct_answer`, and `response_drafter` (explicitly enforcing `human_summary` first, 4-tier authority separation, zero DIY repair steps, and honest abstention).
3. `src/rag/graph/nodes.py` — Pure, dependency-injected node functions:
   - `load_state_node`
   - `intent_understand_node`
   - `safe_refusal_node`
   - `direct_answer_node`
   - `query_planner_node`
   - `retrieve_worker_node` (invoked via `Send()` per `SubQuery`)
   - `merge_context_node` (dedup + hoist `urgent_advisories`)
   - `context_grader_node` (scores chunks + sufficiency check + generates `planner_feedback` on failure)
   - `response_drafter_node` (handles both grounded synthesis and `abstention_reason` mode)
   - `response_validator_node` (Presidio + urgent banner + DIY guardrail)
   - `persist_state_node` (builds final `ChatResponse` dict + updates `active_vehicle` and `messages`)
4. `src/rag/graph/routers.py`:
   - `route_after_intent(state)` (`safe_refusal` | `direct_answer` | `query_planner` | `response_drafter` for out-of-PoC scope)
   - `fan_out_sub_queries(state) -> list[Send]`
   - `route_after_grader(state)` (`query_planner` if irrelevant & `retry_count < 3` else `response_drafter`)
   - `route_after_validator(state)` (`response_drafter` if guardrail failed & `repair_count < 1` else `persist_state`)
5. `src/rag/graph/builder.py`:
   - `build_rag_graph(deps: GraphDependencies, checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph`
6. `tests/rag/test_graph_flow.py`:
   - End-to-end mocked LangGraph tests covering **all 6 execution paths**:
     1. Happy path: multi-sub-query `Send()` fan-out → grader pass → drafter → Presidio validator → `ChatResponse` with `human_summary` first.
     2. Jailbreak / out-of-domain → `safe_refusal` (never calls `query_planner` or retriever).
     3. Follow-up question on Turn 2 (using `MemorySaver` checkpointer with same `session_id`) → `direct_answer` → `response_validator`.
     4. Irrelevant retrieval retry loop → loops `context_grader -> query_planner` with feedback, succeeds on retry 2.
     5. Retry exhaustion (`retry_count == 3`) → routes to `response_drafter` in honest abstention mode (`status="abstained_no_evidence"`).
     6. Guardrail violation → triggers 1 repair pass back to `response_drafter`, then passes `persist_state`.

#### Verification Commands
```bash
uv run pytest tests/rag/test_graph_flow.py -v
```

#### Acceptance Criteria & Human Review Gate
- All 6 graph paths verified deterministically with `MemorySaver`.
- `docs/sprints/sprint-04-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 5: FastAPI Endpoints, Langfuse Monitoring & Postgres Usage Analytics

**Goal:** Expose the compiled LangGraph via FastAPI endpoints (sync + SSE streaming), integrate Langfuse Cloud tracing/scoring, and persist non-PII product analytics into Postgres `usage_events`.

#### Exact Files to Create
1. `src/rag/observability/__init__.py`
2. `src/rag/observability/langfuse_client.py`:
   - Builds `langfuse.langchain.CallbackHandler` (no-op gracefully when keys are unset in local tests).
   - Helper `record_langfuse_scores(trace_id, guardrails, helpful=None)`.
3. `src/rag/observability/usage_repo.py`:
   - Async Postgres repository (`psycopg` pool) with `init_schema()` creating `usage_events` table (`id`, `created_at`, `session_id`, `turn_id`, `status`, `intent_label`, `vehicle_make`, `vehicle_model`, `vehicle_year`, `vin_decoded`, `urgent_advisory_type`, `grader_retries`, `pii_redactions_count`, `latency_ms`, `helpful`, `citation_clicks`).
   - Methods: `log_event(...)`, `record_feedback(turn_id, helpful)`, `increment_citation_click(turn_id)`, `get_metrics_summary(days: int = 7) -> MetricsSummaryResponse`.
   - Includes an in-memory fallback implementation (`InMemoryUsageRepo`) for local unit tests without Postgres.
4. `src/rag/api/__init__.py`
5. `src/rag/api/dependencies.py` — FastAPI lifespan wiring (`AsyncPostgresSaver` if `DATABASE_URL` set else `MemorySaver`, `QdrantHybridRetriever`, `PresidioPIIScrubber`, `UsageRepo`, `RagGraph`).
6. `src/rag/api/routes.py`:
   - `POST /api/v1/chat` (rate-limited via `slowapi`, returns `ChatResponse`).
   - `POST /api/v1/chat/stream` (SSE emitting `event: status` per node transition and `event: final` with validated `ChatResponse` only after `response_validator` completes).
   - `GET /api/v1/sessions/{session_id}` & `DELETE /api/v1/sessions/{session_id}`.
   - `POST /api/v1/feedback` & `POST /api/v1/metrics/citation-click`.
   - `GET /api/v1/metrics/summary` (protected by `Authorization: Bearer <ADMIN_METRICS_TOKEN>`).
   - `GET /health` (reports status of `qdrant`, `postgres`, `presidio`).
7. `src/rag/api/main.py` — FastAPI app factory with CORS (allowing Vercel frontend origin) and exception handlers.
8. `tests/rag/test_api.py` — FastAPI `TestClient` / `httpx.AsyncClient` tests covering all endpoints, SSE stream event ordering, admin bearer auth (401 without token, 200 with token), and feedback/metrics aggregation.

#### Verification Commands
```bash
uv run pytest tests/rag/test_api.py -v
```

#### Acceptance Criteria & Human Review Gate
- All API routes, SSE streaming, auth checks, and metrics aggregation tests pass.
- `docs/sprints/sprint-05-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 6: Simple Vercel Frontend App + `/admin` Usage Dashboard

**Goal:** Build a clean, minimal, responsive Next.js (App Router + Tailwind CSS) web app ready for Vercel deployment, featuring the conversational safety UI (`human_summary` first, urgent banner, 4-tier authority cards, clickable citations) and the `/admin` usage stats dashboard.

#### Exact Files to Create (`frontend/`)
1. Initialize Next.js TypeScript + Tailwind app in `frontend/` (`package.json`, `tsconfig.json`, `next.config.ts`).
2. `frontend/src/types/rag.ts` — TypeScript interfaces mirroring `ChatResponse` and `MetricsSummaryResponse`.
3. `frontend/src/components/UrgentBanner.tsx` — High-contrast red/amber alert card for `DO_NOT_DRIVE` / `PARK_OUTSIDE`.
4. `frontend/src/components/ResponseCard.tsx` — Renders:
   - Prominent **`human_summary`** lead card at top.
   - `UrgentBanner` (if any).
   - Expandable **4-tier Source Authority** sections (`Official Safety`, `Dealer Bulletins`, `OBD-II Reference`, `Unverified Owner Reports`).
   - Clickable citation chips (firing `POST /api/v1/metrics/citation-click`) + thumbs up/down feedback buttons (firing `POST /api/v1/feedback`).
   - Follow-up suggestion pills + persistent safety disclaimer + `data_as_of` badge.
5. `frontend/src/app/page.tsx` — Main chat page with VIN / vehicle / symptom input bar, live SSE node progress indicator (`Planning → Retrieving → Grading → Drafting → Validating`), session persistence in `localStorage`, and "New Session" button.
6. `frontend/src/app/api/admin/metrics/route.ts` — Next.js server-side proxy calling backend `GET /api/v1/metrics/summary` using server-only `process.env.ADMIN_METRICS_TOKEN` (never exposed to the browser).
7. `frontend/src/app/admin/page.tsx` — Simple dashboard displaying KPI cards (Total Queries, Unique Sessions, VIN Lookup Rate, Urgent Alerts Triggered, Out-of-Scope Abstention Rate, PII Redactions, Citation CTR, Helpfulness %) and a table of top queried vehicles.
8. `frontend/.env.example` (`NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`, `ADMIN_METRICS_TOKEN=`).

#### Verification Commands
```bash
cd frontend && npm ci && npm run lint && npm run build
```

#### Acceptance Criteria & Human Review Gate
- `npm run build` succeeds with zero TypeScript or lint errors.
- No backend API keys referenced in any `NEXT_PUBLIC_*` variable.
- `docs/sprints/sprint-06-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 7: Docker, GitHub Actions CI/CD & Production Deployment (Railway + Vercel)

**Goal:** Containerize the FastAPI backend for Railway (CPU-only FastEmbed + pre-downloaded spaCy model for fast cold boot), configure GitHub Actions CI/CD with secret scanning and PRD safety gates, and deploy both services live.

#### Exact Files to Create
1. `Dockerfile` (at repo root):
   - Base: `python:3.12-slim` + `uv`.
   - Installs runtime deps (CPU `fastembed`, `presidio`, `spacy` `en_core_web_sm` pre-downloaded during image build so container startup is fast).
   - Copies only `pyproject.toml`, `uv.lock`, `src/` (guaranteed `.env` excluded via `.dockerignore`).
   - Entrypoint: `uvicorn rag.api.main:app --host 0.0.0.0 --port ${PORT:-8000}`.
2. `railway.toml` — Healthcheck path `/health`, restart policy.
3. `.github/workflows/ci.yml`:
   - Job 1: `gitleaks/gitleaks-action` secret scan.
   - Job 2: Backend lint (`ruff`), unit tests, LangGraph flow tests, **Presidio Zero-PII Gate**, **Urgent Banner Gate**, and API tests (`uv run pytest tests/ -v`).
   - Job 3: Frontend `npm ci && npm run lint && npm run build`.
   - Job 4: `docker build` smoke check.
4. `.github/workflows/deploy.yml` (runs on push to `main` after CI passes):
   - Deploys backend to Railway using `RAILWAY_TOKEN` secret + runs `curl -f https://<railway-url>/health` smoke check.
   - Deploys frontend to Vercel using `VERCEL_TOKEN` secret.
5. `docs/deployment-runbook.md` — Step-by-step checklist for setting Railway Variables, Qdrant Cloud credentials, Langfuse keys, Vercel Env Vars, and OpenRouter monthly spend cap.

#### Verification Commands
```bash
docker build -t autosafety-rag-backend:local .
uv run pytest tests/ -v
```

#### Acceptance Criteria & Human Review Gate
- Docker image builds cleanly and `/health` returns `200 OK` locally.
- CI passes on GitHub Actions; live Railway + Vercel URLs verified.
- `docs/sprints/sprint-07-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Final Phase 1 Sign-Off.**

---

## 5. Phase 2 Preview (Deferred Until After Phase 1 Testing)

### Sprint 8 (Post-v1): Drop-In Knowledge Graph Adapter
Once Phase 1 Hybrid Retrieval is tested and validated in production:
1. Build `src/rag/retrieval/knowledge_graph.py` (`GraphRetriever` implementing `RetrieverAdapter`, `datasource_name="knowledge_graph"`) backed by embedded **DuckDB** or **KuzuDB** reading the Gold Parquet Graph tables from [schema.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/schema.md) (`SHARES_POWERTRAIN_WITH`, `EDGES_INV_RECALL`, `EDGES_VEHICLE_DEFECT_STATS`, `EDGES_DTC_COMPONENT`).
2. Register `GraphRetriever` into `RetrieverRegistry` when `ENABLE_GRAPH_RETRIEVER=true`.
3. Enable `"knowledge_graph"` in `query_planner` prompt — **zero changes required** to `context_retriever`, `context_grader`, `response_drafter`, `response_validator`, FastAPI routes, or the frontend.
