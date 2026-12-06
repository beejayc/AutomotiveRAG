# Sprint 4 Walkthrough — LangGraph 9-Node Agentic State Machine

## What Was Built (Plain English)
- **Wired the complete 9-stage AutoSafety Intelligence LangGraph state machine (`src/rag/graph/`):** Connects session loading, intent & jailbreak classification, query planning, parallel sub-query retrieval via LangGraph `Send()`, deduplication & urgent advisory hoisting, relevance grading with a 3-retry feedback loop, human-first response drafting, Microsoft Presidio + safety validation with a 1-pass repair loop, and final response assembly.
- **Versioned, auditable prompts (`src/rag/graph/prompts.py`):** Centralizes `QUERY_PLANNER_SYSTEM_PROMPT`, `DIRECT_ANSWER_SYSTEM_PROMPT`, and `RESPONSE_DRAFTER_SYSTEM_PROMPT` (`PROMPT_VERSION = "1.0.0"`) plus the `DraftOutput` contract and prompt formatting helpers, strictly enforcing `human_summary` first, 4-tier source authority separation, mandatory urgent safety wording, zero DIY mechanical repair instructions, and honest abstention.
- **Pure, dependency-injected nodes & deterministic routers (`nodes.py`, `routers.py`, `builder.py`):** Every node is a stateless async function accepting `(state, deps: GraphDependencies)` with full Google-style docstrings, canonicalizing vehicle filters via `src/ingestion/canonicalizer.py`, isolating per-retry `raw_context` batches cleanly despite the `operator.add` reducer, and compiling with any LangGraph checkpointer (`MemorySaver` in tests, `AsyncPostgresSaver` in Sprint 5+).
- **Verified all 6 mandatory execution paths offline (`tests/rag/test_graph_flow.py`):** Covers multi-sub-query `Send()` fan-out + Presidio scrubbing + urgent banner enforcement, jailbreak/out-of-domain deterministic refusal, Turn 2 follow-up via `MemorySaver` (`direct_answer`), grader retry loop succeeding on attempt 2, retry exhaustion (`retry_count == 3`) honest abstention, guardrail violation 1-pass repair loop, and out-of-PoC scope abstention.

## Files Created / Modified
- [src/rag/graph/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/__init__.py) — Package exports for `build_rag_graph`, `GraphDependencies`, `DraftOutput`, prompts, nodes, and routers.
- [src/rag/graph/prompts.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/prompts.py) — Versioned system prompts, `DraftOutput` schema, and evidence/advisory prompt builders with full docstrings.
- [src/rag/graph/routers.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/routers.py) — Pure conditional routing functions (`route_after_intent`, `fan_out_sub_queries`, `route_after_grader`, `route_after_validator`).
- [src/rag/graph/nodes.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/nodes.py) — `GraphDependencies` container, deterministic entity/canonicalization helpers, and all 11 LangGraph node functions with comprehensive docstrings.
- [src/rag/graph/builder.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/graph/builder.py) — `build_rag_graph(deps, checkpointer=...)` compiling the full `StateGraph(AgentState)`.
- [tests/rag/test_graph_flow.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_graph_flow.py) — 9 deterministic offline tests verifying pure routers and all 6+ end-to-end graph execution paths with `MemorySaver`.

## How It Works (Quick Flow)
```mermaid
flowchart TD
    START([START]) --> LOAD[load_state]
    LOAD --> INTENT[intent_understand]

    INTENT -->|jailbreak / out_of_domain| REFUSE[safe_refusal]
    INTENT -->|out_of_poc_scope| DRAFT[response_drafter]
    INTENT -->|followup + prior context| DIRECT[direct_answer]
    INTENT -->|safety_query| PLAN[query_planner]

    REFUSE --> PERSIST[persist_state]
    DIRECT --> VALID[response_validator]

    PLAN -->|"Send() fan-out (1..N)"| WORKER[retrieve_worker]
    WORKER --> MERGE["merge_context\n(dedup + hoist urgent flags)"]
    MERGE --> GRADE[context_grader]

    GRADE -->|"irrelevant & retry < 3\n(with planner_feedback)"| PLAN
    GRADE -->|"sufficient OR retry >= 3"| DRAFT

    DRAFT --> VALID
    VALID -->|"guardrail failed & repair < 1"| DRAFT
    VALID -->|"valid OR repair >= 1"| PERSIST
    PERSIST --> END([END])
```

## Verification & Test Results
- `uv run pytest tests/rag/test_graph_flow.py -v` → **9 passed, 0 failed** (3.43s, 100% offline with `MemorySaver` + real local Microsoft Presidio)
- `uv run pytest tests/rag/ -v` → **61 passed, 0 failed** (Sprints 0–4 combined)
- `uv run pytest tests/ -q` → **126 passed, 0 failed** (61 RAG + 65 existing ingestion tests — zero regressions)

## How You Can Review / Test It Locally
Run the Sprint 4 end-to-end LangGraph state machine suite:
```bash
uv run pytest tests/rag/test_graph_flow.py -v
```
Run the full RAG regression suite (Sprints 0–4):
```bash
uv run pytest tests/rag/ -v
```

## Ready for Next Sprint?
- [x] All 9 conceptual stages (11 node functions), dynamic `Send()` fan-out, 3-retry grader loop, and 1-pass validator repair loop wired and tested.
- [x] All 6 mandatory execution paths verified deterministically with `MemorySaver`.
- [x] `ChatResponse` always serializes `human_summary` as the first key, strictly separates the 4 source authority tiers, hoists urgent advisories, and scrubs PII via Presidio.
- [x] Comprehensive docstrings added across every module, class, node, router, and helper for long-term maintainability.
- **Notes for Sprint 5:**
  - `build_rag_graph(deps, checkpointer=...)` is ready for FastAPI lifespan wiring with `AsyncPostgresSaver` (when `DATABASE_URL` is set) or `MemorySaver` (in tests).
  - Each node appends its name to `execution_trace["route_taken"]`, and `astream(stream_mode="updates")` will emit clean per-node progress events for `POST /api/v1/chat/stream` (SSE), with `final_response` available only after `persist_state` (post-Presidio validation).
