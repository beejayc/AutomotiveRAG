# Phased Implementation Plan — Phase 2 Knowledge Graph (`ftr-graph-rag`)

> **Branch:** `ftr-graph-rag`  
> **Phase 1 Plan Reference:** [Phased Implementation Plan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/Phased Implementation Plan.md)  
> **System Blueprint:** [System Design (RAG).md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/System Design (RAG).md)  
> **Unified Graph & Vector Schema:** [schema.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/schema.md)  
> **Live Handoff State:** [buildstatus.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/buildstatus.md)  
> **Product Requirements:** [PRD.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/PRD.md)

---

## 0. Locked Architecture Decisions (`ftr-graph-rag`)

| Dimension | Locked Choice | Rationale & Key Constraints |
|---|---|---|
| **Graph Database** | **Neo4j AuraDB Free** (`neo4j+s://...` via official `neo4j` Python async driver) | Matches [schema.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/schema.md) 1:1; native Cypher + `UNIQUE` constraints; zero Railway container RAM/disk overhead; built-in Neo4j Browser for demos. Aggregated `EDGES_VEHICLE_DEFECT_STATS` keeps total nodes/edges safely below AuraDB Free caps (200k nodes / 400k edges). |
| **Query Execution** | **Hybrid Cypher Engine** (Parameterized Templates + Guarded Read-Only Text-to-Cypher) | 5 deterministic, audited Cypher templates cover core automotive safety patterns with predictable latency; an optional `custom_cypher` fallback uses `OPENROUTER_FAST_MODEL` with a strict read-only Cypher validator (`execute_read`, write-clause blocker, forced `LIMIT`, timeout). |
| **Planner Routing** | **Parallel Multi-Datasource `Send()` Fan-Out** | `query_planner` emits 1–4 `SubQuery` items using `qdrant_hybrid` only, `knowledge_graph` only, or **both in parallel** via an optional `graph_intent` hint. Downgrades cleanly to `qdrant_hybrid` when `ENABLE_GRAPH_RETRIEVER=false`. |
| **Context Grading** | **Verbalized Graph Passages + Calibrated Rubric + Smart Merge** | `Neo4jGraphRetriever` formats graph hits as crisp natural-language passages; `merge_context_node` merges Qdrant + Neo4j hits sharing `(doc_type, source_id)` instead of discarding one; `gemini-decision-1` `_RELEVANCE_RUBRIC` explicitly recognizes shared-powertrain sibling recalls, investigation lineage, and defect stats as high-relevance (`2–3`). |
| **Response & UI Surfacing** | **Top-Level `ChatResponse.graph_relationships`** | Additive, backward-compatible `list[GraphRelationship]` populated **only** from relationships attached to surviving graded evidence. Rendered in `ResponseCard.tsx` as a compact **Knowledge Graph Connections** section below `human_summary`. |
| **Safety & Authority Invariants** | **Zero-PII + 4-Tier Authority + 100% Urgent Hoisting** | `HAS_DEFECT_STATS` maps to `owner_report` (never `official_safety`); Presidio scrubs graph passages; `DO_NOT_DRIVE` / `PARK_OUTSIDE` recalls discovered via graph traversal are hoisted into `urgent_advisories` identically to Qdrant recalls. |

### End-to-End Hybrid GraphRAG Runtime Flow

```mermaid
flowchart TD
    Q[User Query] --> IU[intent_understand]
    IU --> QP["query_planner<br/>(emits 1–4 SubQueries with optional graph_intent)"]
    QP -- "Send(qdrant_hybrid)" --> QR[QdrantHybridRetriever]
    QP -- "Send(vpic_vin)" --> VR[VPICVinRetriever]
    QP -- "Send(knowledge_graph)" --> NGR["Neo4jGraphRetriever<br/>(5 Cypher Templates + Guarded Text-to-Cypher)"]
    QR --> MC["merge_context<br/>(Smart Merge by doc_type+source_id,<br/>attaches graph_relationships & hoists urgent flags)"]
    VR --> MC
    NGR --> MC
    MC --> CG["context_grader (gemini-decision-1)<br/>(Grades verbalized Graph + Qdrant passages;<br/>calibrated for multi-hop & sibling powertrains)"]
    CG -- "Insufficient & retries < 3" --> QP
    CG -- "Sufficient" --> RD[response_drafter]
    RD --> RV["response_validator<br/>(Presidio PII + Urgent Banner + DIY Check)"]
    RV --> PS["persist_state<br/>(ChatResponse with top-level graph_relationships)"]
    PS --> UI["Frontend ResponseCard<br/>(human_summary + Knowledge Graph Connections)"]
```

---

## 1. Mandatory Sprint Execution Protocol (Read Before Every Sprint)

Every sprint is designed so **any coding agent (including smaller/lower-tier models)** can execute it deterministically without making architectural guesses. Every agent executing a sprint **MUST** follow these 6 steps in exact order:

1. **Read Handoff State First:** Read [buildstatus.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/buildstatus.md) and verify that the **previous sprint's status is `APPROVED_BY_HUMAN`** (Sprint 8 may begin once this `ftr-graph-rag.md` plan is approved by the human reviewer). If the previous sprint is still `AWAITING_HUMAN_REVIEW` or `IN_PROGRESS`, **STOP** and ask the human reviewer before writing code.
2. **Implement Strictly Within Scope:** Create/modify ONLY the files listed in the current sprint's specification. Do not prematurely build future sprint features or refactor unrelated modules.
3. **Run All Tests & Checks:** Run the exact verification commands listed in the sprint (both new sprint tests and existing Phase 1 regression tests). Fix any failures until 100% pass.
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

## 3. Phase 2 (`ftr-graph-rag`) Sprint Roadmap

| Sprint | Title | Core Deliverable | Gate |
|---|---|---|---|
| **Sprint 8** | Gold Knowledge Graph Builder & Referential Integrity Gate | `src/ingestion/build_graph_gold.py` — 7 node + 11 edge Gold Parquet tables (`data/gold/graph/`), EPA powertrain edges (`G8a`/`G8b`), `EDGES_VEHICLE_DEFECT_STATS` (`G2`), `EDGES_INV_RECALL` (`G5`), `EDGES_DTC_COMPONENT` (`G7`), referential integrity & AuraDB cap gate (`G10`) | Human Review |
| **Sprint 9** | Neo4j AuraDB Schema Constraints & Idempotent Bulk Loader | `src/ingestion/upload_neo4j.py`, `neo4j>=5.25.0` dependency, `.env.example` Neo4j placeholders, `UNIQUE` constraints + indexes, batched `UNWIND ... MERGE` loader, verification summary | Human Review |
| **Sprint 10** | Graph Config, Contracts & `Neo4jGraphRetriever` (Hybrid Cypher) | `GraphRelationship` & `graph_intent` schemas, Neo4j `RagSettings`, `src/rag/retrieval/knowledge_graph.py` with 5 parameterized Cypher templates + guarded read-only Text-to-Cypher fallback + passage verbalizer | Human Review |
| **Sprint 11** | LangGraph Planner, Smart Merge, Grader Calibration & API Wiring | Enriched `query_planner` prompt, smart `(doc_type, source_id)` merge preserving graph paths, `gemini-decision-1` rubric calibration for multi-hop/sibling evidence, `ChatResponse.graph_relationships`, FastAPI lifespan & `/health` Neo4j probe | Human Review |
| **Sprint 12** | Frontend Knowledge Graph Connections UI & `/admin` Graph Telemetry | `frontend/src/types/rag.ts` sync, `GraphConnectionsCard.tsx` in `ResponseCard.tsx`, Graph usage metric in `usage_events` & `/admin` | Human Review |
| **Sprint 13** | End-to-End Integration, Docker/CI Hygiene & AuraDB Production Cutover | Live AuraDB smoke test script, `ci.yml` GraphRAG test gates, `docs/deployment-runbook.md` AuraDB setup & keep-warm guide, production rollout checklist | Human Review |

---

## 4. Detailed Sprint Specifications

---

### Sprint 8: Gold Knowledge Graph Builder & Referential Integrity Gate

**Goal:** Build the offline Gold Knowledge Graph generator in `src/ingestion/` that reuses existing parsers, canonicalizers, and deduplicators to materialize all **7 node tables** and **11 edge tables** specified in [schema.md §2.2 & §3.2](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/schema.md#L136-L392) as Parquet files under `data/gold/graph/`, verified by automated Referential Integrity (`G10`) and Neo4j AuraDB Free-Tier Cap gates.

#### Exact Files to Create / Modify
1. **Create** `src/ingestion/graph_schema.py`:
   - PyArrow schemas and table registry constants for all 7 node tables (`nodes_manufacturer`, `nodes_vehicle`, `nodes_component`, `nodes_recall`, `nodes_investigation`, `nodes_tsb`, `nodes_dtc`) and 11 edge tables (`edges_mfr_vehicle`, `edges_vehicle_powertrain`, `edges_vehicle_defect_stats`, `edges_recall_vehicle`, `edges_recall_component`, `edges_inv_vehicle`, `edges_inv_component`, `edges_inv_recall`, `edges_tsb_vehicle`, `edges_tsb_component`, `edges_dtc_component`).
   - AuraDB Free-Tier budget constants: `AURADB_MAX_NODES = 200_000`, `AURADB_MAX_RELATIONSHIPS = 400_000`.
2. **Create** `src/ingestion/graph_joins.py`:
   - Pure, unit-testable join/aggregation helpers matching [schema.md §3.2](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/schema.md#L376-L392):
     - `build_vehicle_nodes_from_epa_and_nhtsa(...)` — Rolls up multi-powertrain EPA specs (`vclasses`, `fuel_types`, `drive_types`, `powertrain_signatures`, `mpg_comb_min/max`, `is_ev_available`) with EV guard (`EV_GUARDED_BASE_MODELS`) and merges any NHTSA-only in-scope vehicles.
     - `build_powertrain_edges(epa_records)` — Implements **G8a** (ICE/Hybrid: `(make, cylinders, displ, fuelType1, drive)` where `cylinders IS NOT NULL AND displ IS NOT NULL`, `model_a != model_b`, `abs(year_a - year_b) <= 2`, `vehicle_a < vehicle_b`) and **G8b** (EV: `(make, fuelType1='Electricity', evMotor, drive)` where `evMotor IS NOT NULL`, preventing false cross-platform EV matches).
     - `build_vehicle_defect_stats_edges(deduped_complaints)` — Implements **G2** (`GROUP BY vehicle_key, component_id`, excluding `UNKNOWN OR OTHER`, computing `complaint_count`, `crash_count`, `fire_count`, `injury_count`, `death_count`, `towed_count`, `medical_attn_count`, `avg_mileage_valid`, `latest_complaint_date`).
     - `build_inv_recall_edges(deduped_investigations, recall_ids)` — Implements **G5** using `canonicalize_campaign_id` so 6-char (`24V031`) and 9-char (`24V031000`) IDs join cleanly onto `24V-031`.
     - `build_dtc_component_edges(dtc_records, component_nodes)` — Implements **G7** via deterministic SAE J2012 subsystem taxonomy (`derive_dtc_taxonomy`) + OBDex `affected_components[]` keyword matching with `mapping_method` (`"sae_taxonomy" | "keyword"`) and `confidence`.
     - `validate_graph_referential_integrity(nodes, edges)` — Implements **G10** asserting 100% FK coverage across all 11 edge tables (0 dangling endpoints) and checking total node/edge counts against AuraDB Free limits.
3. **Create** `src/ingestion/build_graph_gold.py`:
   - CLI + library entry point `build_graph_gold_artifacts(rawdata_dir=..., output_dir=PROJECT_ROOT / "data" / "gold" / "graph")`.
   - Reuses existing `parse_recalls`, `parse_complaints`, `parse_tsbs`, `parse_investigations`, `parse_epa_vehicles`, `parse_obdex_dtcs` from `src/ingestion/parsers.py` and `deduplicate_*` from `src/ingestion/dedup.py` (do **not** duplicate parsing logic).
   - Writes all 18 Parquet files (`nodes_*.parquet`, `edges_*.parquet`) plus `data/gold/graph/graph_build_summary.json` containing node/edge counts, `INV → RCL` join rate, powertrain edge breakdown (`ice_hybrid` vs `ev`), and quality-gate pass/fail flags.
4. **Create** `tests/ingestion/test_graph_gold.py`:
   - Offline unit tests with synthetic fixtures verifying:
     - `G8a` & `G8b` powertrain edges (verifies `BLAZER` ICE vs `BLAZER EV` never falsely collide; verifies `abs(year_a - year_b) <= 2` and `vehicle_a < vehicle_b`).
     - `G2` `EDGES_VEHICLE_DEFECT_STATS` aggregation math (`avg_mileage_valid` excludes invalid/zero mileage; `UNKNOWN OR OTHER` excluded).
     - `G5` `INV → RCL` normalized campaign ID join (`24V031` and `24V031000` both match `24V-031`).
     - `G7` `DTC → Component` mapping produces valid `mapping_method` and `confidence`.
     - `G10` referential integrity gate catches dangling edges and passes on clean tables.

#### Verification Commands
```bash
uv run ruff check src/ingestion/ tests/ingestion/
uv run pytest tests/ingestion/test_graph_gold.py -v
uv run pytest tests/ -v
# Optional full local build against dataset/rawdata/:
uv run python -m ingestion.build_graph_gold
```

#### Acceptance Criteria & Human Review Gate
- All new and existing ingestion + RAG tests pass (`0` regressions).
- Running `build_graph_gold` produces all 18 Parquet tables + `graph_build_summary.json` with `referential_integrity_passed: true` and node/edge counts well under AuraDB Free caps (200k / 400k).
- `docs/sprints/sprint-08-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 9: Neo4j AuraDB Schema Constraints & Idempotent Bulk Loader

**Goal:** Add the official `neo4j` Python driver, configure Neo4j AuraDB environment variables cleanly, and build an idempotent bulk uploader (`src/ingestion/upload_neo4j.py`) that creates all `UNIQUE` constraints and indexes from [schema.md §4](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/designdocs/schema.md#L395-L407) and loads the Gold Graph Parquet tables via batched `UNWIND ... MERGE`.

#### Exact Files to Create / Modify
1. **Modify** `pyproject.toml` (and sync `uv.lock`):
   - Add `"neo4j>=5.25.0"` to `[project.dependencies]`.
2. **Modify** `.env.example`:
   - Add empty placeholders under a `# Neo4j AuraDB Knowledge Graph (Phase 2)` section:
     - `NEO4J_URI=` (e.g., `neo4j+s://<instance>.databases.neo4j.io`)
     - `NEO4J_USERNAME=neo4j`
     - `NEO4J_PASSWORD=`
     - `NEO4J_DATABASE=neo4j`
     - `ENABLE_GRAPH_RETRIEVER=false`
     - `ENABLE_GRAPH_TEXT_TO_CYPHER=true`
3. **Create** `src/ingestion/neo4j_schema.py`:
   - Deterministic list of Cypher DDL statements (`CONSTRAINTS_AND_INDEXES`):
     - `UNIQUE` constraints on:
       - `Manufacturer(mfr_id)`
       - `Vehicle(vehicle_key)`
       - `Component(component_id)`
       - `Recall(campaign_id)`
       - `Investigation(action_number)`
       - `TSB(nhtsa_id)`
       - `DTC(code)`
     - Secondary lookup indexes on `Vehicle(make, model, year)`, `Component(l1_category)`, `Recall(do_not_drive, park_outside)`, `Investigation(status)`.
   - Declarative loader specs (`NODE_LOAD_SPECS`, `EDGE_LOAD_SPECS`) mapping each Gold Parquet filename to its parameterized `UNWIND $rows AS row MERGE ... SET ...` Cypher statement.
4. **Create** `src/ingestion/upload_neo4j.py`:
   - CLI + library module loading all 7 node tables first, then all 11 edge tables in configurable batches (`batch_size=1000`) with retry/backoff on transient AuraDB errors.
   - Supports `--dry-run` (validates Parquet files + prints Cypher plan without connecting to Neo4j), `--graph-dir` (default `data/gold/graph`), and `--verify-only` (queries live node/relationship counts by label/type and compares against `graph_build_summary.json`).
   - Masks `NEO4J_PASSWORD` in all logs and summaries.
5. **Create** `tests/ingestion/test_upload_neo4j.py`:
   - Offline tests with a mocked Neo4j driver/session verifying:
     - All 7 `UNIQUE` constraints and secondary indexes are executed before data load.
     - All 7 node tables load before any of the 11 edge tables.
     - Batching splits large Parquet tables cleanly and every Cypher query uses `UNWIND $rows` + `MERGE` (idempotent re-runs).
     - `--dry-run` runs with zero network calls.

#### Verification Commands
```bash
uv run ruff check src/ingestion/ tests/ingestion/
uv run pytest tests/ingestion/test_upload_neo4j.py -v
uv run pytest tests/ -v
# Optional dry-run against local Gold Graph Parquet:
uv run python -m ingestion.upload_neo4j --dry-run
# Optional live AuraDB load (once NEO4J_* env vars are set in .env):
uv run python -m ingestion.upload_neo4j
```

#### Acceptance Criteria & Human Review Gate
- All offline loader tests and existing test suites pass.
- `--dry-run` validates all 18 Parquet tables cleanly.
- If user has AuraDB credentials ready, live load + `--verify-only` confirms 100% node & edge count parity with `graph_build_summary.json`.
- `docs/sprints/sprint-09-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 10: Graph Config, Schemas & `Neo4jGraphRetriever` (Hybrid Cypher Engine)

**Goal:** Extend `RagSettings` and Pydantic contracts (`GraphRelationship`, `SubQuery.graph_intent`, `EvidenceItem.graph_relationships`), and implement `Neo4jGraphRetriever` (`datasource_name = "knowledge_graph"`) with **5 deterministic parameterized Cypher templates**, a **guarded read-only Text-to-Cypher fallback**, and a **natural-language passage verbalizer** ready for `gemini-decision-1` grading.

#### Exact Files to Create / Modify
1. **Modify** `src/rag/config.py`:
   - Add Neo4j fields to `RagSettings`:
     - `neo4j_uri: str | None = None`
     - `neo4j_username: str = "neo4j"`
     - `neo4j_password: SecretStr | None = None`
     - `neo4j_database: str = "neo4j"`
     - `enable_graph_text_to_cypher: bool = True`
     - `graph_query_timeout_seconds: float = Field(default=6.0, ge=1.0, le=30.0)`
     - `graph_max_results: int = Field(default=15, ge=1, le=50)`
   - Update `validate_production_secrets()`: if `self.enable_graph_retriever` is `True`, require `NEO4J_URI` and `NEO4J_PASSWORD`.
2. **Modify** `src/rag/schemas.py`:
   - Add `GraphIntent = Literal["shared_powertrain", "investigation_lineage", "defect_stats", "dtc_component_bridge", "oem_safety_rollup", "custom_cypher"]`.
   - Add `GraphRelationship(BaseModel)`:
     - `source_label: str`, `source_id: str`, `relationship: str`, `target_label: str`, `target_id: str`, `summary: str = ""`.
   - Add optional field on `SubQuery`: `graph_intent: GraphIntent | None = None`.
   - Add optional field on `EvidenceItem`: `graph_relationships: list[GraphRelationship] = Field(default_factory=list)`.
   - Add additive top-level field on `ChatResponse`: `graph_relationships: list[GraphRelationship] = Field(default_factory=list)` (keeping `human_summary` strictly as the **first** field!).
3. **Create** `src/rag/retrieval/cypher_guard.py`:
   - Read-only Cypher validator `validate_readonly_cypher(cypher: str, *, max_limit: int = 25) -> str`:
     - Strips comments and checks case-insensitively against forbidden write/admin clauses (`CREATE`, `MERGE`, `DELETE`, `DETACH`, `SET`, `REMOVE`, `DROP`, `CALL`, `LOAD CSV`, `FOREACH`, `APOC.`, `DBMS.`) outside string literals.
     - Rejects multi-statement queries (`;`).
     - Requires `MATCH` and `RETURN`.
     - Appends or clamps `LIMIT` to `<= max_limit`.
     - Raises `UnsafeCypherError` on any violation.
4. **Create** `src/rag/retrieval/knowledge_graph.py`:
   - Implements `RetrieverAdapter` (`datasource_name = "knowledge_graph"`):
     - **5 Parameterized Cypher Templates:**
       1. `shared_powertrain`: `Vehicle -[:SHARES_POWERTRAIN_WITH]- PeerVehicle` + optional linked `Recall` / `Investigation` on peer vehicles.
       2. `investigation_lineage`: `Investigation -[:LED_TO]-> Recall` + `INVESTIGATES` vehicles + `FOCUSES_ON` components (supports lookup by `campaign_ids`, `vehicle_keys`, or `makes`/`models`/`years`).
       3. `defect_stats`: `Vehicle -[r:HAS_DEFECT_STATS]-> Component` ordered by severity (`death_count`, `fire_count`, `crash_count`, `complaint_count`) — mapped to `doc_type="complaint"` / `source_authority="owner_report"` with synthetic `source_id="graph:defect_stats:{vehicle_key}:{component_id}"`.
       4. `dtc_component_bridge`: `DTC -[:MAPS_TO_COMPONENT]-> Component <-[:TARGETS_COMPONENT|ADDRESSES_COMPONENT]- Recall/TSB` filtered to the user's vehicle when provided.
       5. `oem_safety_rollup`: `Manufacturer -[:PRODUCES]-> Vehicle <-[:AFFECTS]- Recall` (supports filtering by `makes`, `years`, urgent `do_not_drive` / `park_outside`, or component).
     - **Hybrid Text-to-Cypher Fallback (`custom_cypher`):**
       - Only triggered when `sub_query.graph_intent == "custom_cypher"` (or no template matches) AND `enable_graph_text_to_cypher=True` AND a fast LLM is injected.
       - Generates a single read-only Cypher query given the concise Neo4j schema prompt, validates it with `validate_readonly_cypher(...)`, and executes inside Neo4j `session.execute_read(...)`.
       - Any validation failure or Neo4j error fails closed (returns `[]` with warning log; never crashes the LangGraph turn).
     - **Natural-Language Verbalizer & `GraphRelationship` Extractor:**
       - Converts each template/Cypher result into a grounded, readable `EvidenceItem` with explicit traversal path text, `do_not_drive` / `park_outside` / `crash_flag` / `fire_flag` preserved, valid `doc_type` & `source_authority`, and populated `graph_relationships`.
   - Export `Neo4jGraphRetriever` from `src/rag/retrieval/__init__.py`.
5. **Create** `tests/rag/test_knowledge_graph.py`:
   - **Cypher Guardrail Suite:** 12+ adversarial tests verifying `CREATE`, `MERGE`, `DETACH DELETE`, `SET`, `CALL dbms...`, `LOAD CSV`, semicolon injection, and comment-obfuscated writes are all blocked; valid `MATCH ... RETURN` passes with clamped `LIMIT`.
   - **5-Template Retrieval Suite:** Mocked Neo4j async driver verifying every template produces valid `EvidenceItem`s, accurate `source_authority` (confirming `defect_stats` is strictly `owner_report`), preserved `DO_NOT_DRIVE` / `PARK_OUTSIDE` flags, readable passage text, and structured `GraphRelationship` entries.
   - **Hybrid Text-to-Cypher Fallback Suite:** Verifies valid LLM-generated Cypher executes read-only, while unsafe LLM-generated Cypher is blocked and returns `[]` gracefully.
   - **Config & Schema Tests:** Verify `SecretStr` masks `neo4j_password`, `ChatResponse` still has `human_summary` first, and `validate_production_secrets()` enforces Neo4j secrets only when `enable_graph_retriever=True`.

#### Verification Commands
```bash
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/test_knowledge_graph.py tests/rag/test_config_and_schemas.py -v
uv run pytest tests/ -v
```

#### Acceptance Criteria & Human Review Gate
- 100% of Cypher injection / write-guard tests pass offline.
- All 5 templates + hybrid Text-to-Cypher fallback verified offline with mocked Neo4j driver.
- `docs/sprints/sprint-10-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 11: LangGraph Planner, Smart Merge, Grader Calibration & FastAPI Wiring

**Goal:** Wire `Neo4jGraphRetriever` into the 9-node LangGraph state machine, upgrade `query_planner` routing, implement smart Qdrant + Graph evidence merging, calibrate `gemini-decision-1` for multi-hop/sibling-powertrain evidence, populate top-level `ChatResponse.graph_relationships`, and register the Neo4j driver in FastAPI lifespan + `/health`.

#### Exact Files to Create / Modify
1. **Modify** `src/rag/graph/prompts.py`:
   - Upgrade `build_query_planner_system_prompt(enable_graph_retriever=True)` with:
     - Clear decision matrix for **Hybrid-only (`qdrant_hybrid`)**, **Graph-only (`knowledge_graph`)**, and **Parallel Graph + Hybrid** planning.
     - Explicit listing of the 6 `graph_intent` values (`shared_powertrain`, `investigation_lineage`, `defect_stats`, `dtc_component_bridge`, `oem_safety_rollup`, `custom_cypher`) and when to use each.
     - Retry guidance: when `planner_feedback` indicates missing direct recalls, consider `shared_powertrain` or `dtc_component_bridge`.
   - Update `format_evidence_for_prompt(...)` to include a compact `| graph_links=...` annotation when `item.graph_relationships` is non-empty so `response_drafter` accurately explains graph-derived connections.
2. **Modify** `src/rag/llm/gemini_decision.py`:
   - Update `_RELEVANCE_RUBRIC` levels 2 and 3 so `gemini-decision-1` explicitly scores **graph-verified shared powertrain sibling models, investigation-to-recall lineage, DTC-to-component links, and aggregated component defect statistics** as relevant (`2–3`) rather than misclassifying sibling-model recalls as "1: tangentially related (same automaker)".
   - Include a compact relationship tag in `grade_chunks(...)` document blocks when `chunk.graph_relationships` is non-empty.
3. **Modify** `src/rag/graph/nodes.py`:
   - Update `_canonicalize_sub_query(...)`: preserve `graph_intent` when `datasource == "knowledge_graph"` and `enable_graph_retriever=True`; clear `graph_intent` if downgraded to `qdrant_hybrid`.
   - Update `merge_context_node(...)` with **Smart Merge**:
     - When two items share `(doc_type, source_id)` (e.g., Qdrant full recall narrative + Neo4j `Investigation -[:LED_TO]-> Recall` edge), keep the richer narrative text (preferring the longer grounded text), keep the higher `retrieval_score`, OR-merge safety flags (`do_not_drive`, `park_outside`, `crash_flag`, `fire_flag`), and union `graph_relationships` (deduplicated by `(source_id, relationship, target_id)`).
   - Update `persist_state_node(...)`:
     - Extract and deduplicate `graph_relationships` strictly from the surviving `graded_context` items (never from dropped/ungraded items) and attach them to `ChatResponse.graph_relationships`.
   - Ensure `retrieve_worker_node(...)` respects `max(deps.worker_timeout_seconds, deps.settings.graph_query_timeout_seconds)` for `knowledge_graph` sub-queries.
4. **Modify** `src/rag/api/dependencies.py` and `src/rag/api/routes.py`:
   - In `build_app_container(...)`: when `settings.enable_graph_retriever` is `True` and `settings.neo4j_uri` is configured, initialize `neo4j.AsyncGraphDatabase.driver(...)`, register `Neo4jGraphRetriever` into `RetrieverRegistry`, attach `neo4j_driver` to `AppContainer`, and close it cleanly in `close_app_container(...)`.
   - In `GET /health`: add `"neo4j"` status (`"ok"` via `driver.verify_connectivity()` when enabled, `"disabled"` when `enable_graph_retriever=False`, `"degraded"` on connectivity error).
5. **Modify** `tests/rag/test_graph_flow.py` and `tests/rag/test_api.py`:
   - Add end-to-end LangGraph tests for:
     - **Parallel Qdrant + Neo4j fan-out + Smart Merge:** verifies duplicate `(doc_type, source_id)` merges Qdrant text with Neo4j `graph_relationships`, survives `context_grader`, and surfaces `ChatResponse.graph_relationships`.
     - **Dropped Graph Item Isolation:** verifies that if `context_grader` scores a graph item `< 2`, its `graph_relationships` do **not** appear in `ChatResponse.graph_relationships`.
     - **Feature Flag Off (`enable_graph_retriever=False`):** verifies planner sub-query downgrades cleanly to `qdrant_hybrid` and `graph_relationships == []`.
     - **Urgent Recall via Graph:** verifies a `DO_NOT_DRIVE` recall found via `shared_powertrain` or `investigation_lineage` still hoists into `urgent_advisories` and passes Presidio + urgent banner guardrails.
   - Add API test verifying `/health` reports `neo4j` status (`disabled` vs `ok`) and `/api/v1/chat` serializes `graph_relationships`.

#### Verification Commands
```bash
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/test_graph_flow.py tests/rag/test_api.py tests/rag/test_llm_clients.py -v
uv run pytest tests/ -v
```

#### Acceptance Criteria & Human Review Gate
- All Phase 1 + Phase 2 LangGraph, guardrail, grader, and API tests pass 100% offline.
- `ChatResponse.graph_relationships` only surfaces relationships backed by surviving graded evidence.
- `docs/sprints/sprint-11-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 12: Frontend Knowledge Graph Connections UI & `/admin` Telemetry

**Goal:** Surface top-level Knowledge Graph relationships cleanly in the Next.js chat UI (`ResponseCard.tsx`) whenever a response uses graph evidence, and optionally track `graph_used` / `graph_query_rate` in `usage_events` and `/admin`.

#### Exact Files to Create / Modify
1. **Modify** `src/rag/schemas.py`, `src/rag/observability/usage_repo.py`, and `src/rag/api/routes.py`:
   - Add optional `graph_query_rate: float = Field(default=0.0, ge=0.0, le=1.0)` to `MetricsSummaryResponse`.
   - Add `graph_used BOOLEAN NOT NULL DEFAULT FALSE` column (`ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS graph_used BOOLEAN NOT NULL DEFAULT FALSE`) in `PostgresUsageRepo.init_schema()` and track it in `InMemoryUsageRepo` + `log_event(...)` based on whether `"knowledge_graph"` is in `execution_trace.datasources_queried`.
2. **Modify** `frontend/src/types/rag.ts`:
   - Add `GraphRelationship` interface mirroring Pydantic `GraphRelationship`.
   - Add `graph_relationships: GraphRelationship[]` to `ChatResponse`.
   - Add `graph_query_rate: number` to `MetricsSummaryResponse`.
3. **Create** `frontend/src/components/GraphConnectionsCard.tsx`:
   - Clean, responsive UI card rendered **only when `relationships.length > 0`**.
   - Displays a header badge (`Knowledge Graph Connections · N verified links`) with a collapse/expand toggle (expanded by default when `<= 4` relationships, compact summary with expand when `> 4`).
   - Each relationship renders as a scannable visual pill path:
     - `[source_label: source_id]` — `RELATIONSHIP_BADGE` → `[target_label: target_id]` + 1-line `summary`.
   - Distinct subtle color accents by relationship family (`SHARES_POWERTRAIN_WITH`, `LED_TO`, `HAS_DEFECT_STATS`, `MAPS_TO_COMPONENT`, `AFFECTS` / `TARGETS_COMPONENT`).
4. **Modify** `frontend/src/components/ResponseCard.tsx`:
   - Render `<GraphConnectionsCard relationships={response.graph_relationships} />` right below `human_summary` and `UrgentBanner` (above the detailed markdown and 4-tier evidence accordions) when `response.graph_relationships.length > 0`.
5. **Modify** `frontend/src/app/admin/page.tsx`:
   - Add a **GraphRAG Usage Rate** KPI card showing `graph_query_rate` as a percentage alongside existing KPIs.
6. **Modify** `tests/rag/test_api.py`:
   - Verify `graph_query_rate` aggregation in `/api/v1/metrics/summary` and Pydantic ↔ TypeScript contract parity.

#### Verification Commands
```bash
uv run ruff check src/rag/ tests/rag/
uv run pytest tests/rag/test_api.py -v
cd frontend && npm run typecheck && npm run lint && npm run build
```

#### Acceptance Criteria & Human Review Gate
- `npm run typecheck`, `npm run lint`, and `npm run build` pass with `0` errors and `0` warnings.
- `ResponseCard` hides `GraphConnectionsCard` completely when `graph_relationships` is empty (no visual clutter on Qdrant-only answers) and displays clean top-level relationship paths when Neo4j was used.
- `docs/sprints/sprint-12-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Human Sign-Off.**

---

### Sprint 13: End-to-End Integration, CI/CD Hygiene & AuraDB Production Cutover

**Goal:** Verify the full GraphRAG stack end-to-end against live Neo4j AuraDB, add GraphRAG safety/unit gates to GitHub Actions CI, and document Neo4j AuraDB provisioning, Railway environment variables, and free-tier keep-warm hygiene in `docs/deployment-runbook.md`.

#### Exact Files to Create / Modify
1. **Create** `scripts/smoke_test_graphrag.py`:
   - Opt-in manual verification script (never run in offline CI) that connects to Neo4j AuraDB + runs 5 canonical GraphRAG benchmark queries (shared powertrain, investigation-to-recall lineage, component defect stats, DTC-to-component bridge, and a hybrid Qdrant + Graph query) and prints latency, `datasources_queried`, `graph_relationships`, and `human_summary`.
2. **Modify** `.github/workflows/ci.yml`:
   - Ensure the backend job explicitly runs the **Cypher Read-Only Guardrail Gate** (`uv run pytest tests/rag/test_knowledge_graph.py -v`) alongside the existing Presidio Zero-PII Gate and Urgent Banner Gate, plus `tests/ingestion/test_graph_gold.py` and `tests/ingestion/test_upload_neo4j.py`.
3. **Modify** `docs/deployment-runbook.md`:
   - Add a dedicated **Phase 2: Neo4j AuraDB Setup & Cutover** section:
     - Provisioning Neo4j AuraDB Free and copying `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`.
     - Running `uv run python -m ingestion.build_graph_gold` and `uv run python -m ingestion.upload_neo4j` (with `--verify-only` check).
     - Setting Railway env vars (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE=neo4j`, `ENABLE_GRAPH_RETRIEVER=true`, `ENABLE_GRAPH_TEXT_TO_CYPHER=true`).
     - Verifying `GET /health` returns `"neo4j": "ok"`.
     - AuraDB Free 3-day inactivity keep-warm note (e.g., lightweight scheduled `/health` ping).
     - Rollback procedure (`ENABLE_GRAPH_RETRIEVER=false` instantly reverts to Phase 1 Qdrant-only with zero redeploy).
4. **Modify** `README.md`:
   - Update Architecture Overview Mermaid diagram and feature bullets to reflect Phase 2 Neo4j AuraDB Hybrid GraphRAG + Knowledge Graph Connections UI.

#### Verification Commands
```bash
uv run ruff check src/ tests/
uv run pytest tests/ -v
cd frontend && npm run typecheck && npm run lint && npm run build
docker build -t autosafety-rag-backend:graph-rag .
```

#### Acceptance Criteria & Human Review Gate
- Full backend test suite (ingestion + RAG + Cypher guardrails + Presidio + Urgent Banner + API) passes 100%.
- Frontend build and Docker container build succeed cleanly with zero secret leaks.
- `docs/sprints/sprint-13-walkthrough.md` created.
- `buildstatus.md` updated to `AWAITING_HUMAN_REVIEW`. **STOP for Final Phase 2 (`ftr-graph-rag`) Sign-Off.**
