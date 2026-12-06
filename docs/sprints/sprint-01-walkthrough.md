# Sprint 1 Walkthrough — Hybrid LLM & `gemini-decision-1` Client Layer

## What Was Built (Plain English)
- **Synced the updated default generative models across config, env template, plan, and tests:** `google/gemini-4-hydrogen` for `query_planner` (`OPENROUTER_PLANNER_MODEL`), `google/gemini-3.8-flash` for `response_drafter` and `direct_answer` (`OPENROUTER_DRAFTER_MODEL` / `OPENROUTER_FAST_MODEL`), and `gemini-decision-1` for calibrated decisions (`DECISION_MODEL`).
- **Defined pluggable decision Protocols (`src/rag/llm/protocols.py`):** Runtime-checkable `IntentClassifier`, `ContextGrader`, and `SafetyDecisionChecker` interfaces plus typed Pydantic outputs (`IntentResult`, `ChunkGrade`, `SufficiencyResult`, `SafetyCheckResult`) so decision backends can be swapped via config without touching graph nodes.
- **Built the OpenRouter generative LLM factory (`src/rag/llm/openrouter_client.py`):** Resolves tiered models (`planner`, `drafter`, `fast`), configures OpenRouter headers (`HTTP-Referer`, `X-Title: AutoSafety Intelligence`), and provides `invoke_structured` / `ainvoke_structured` helpers with clean `LLMInvocationError` wrapping.
- **Built the direct Google GenAI `v1beta` `gemini-decision-1` adapter (`src/rag/llm/gemini_decision.py`):** Evaluates calibrated `noul` (jailbreak, evidence sufficiency, DIY repair detection), `choice` (domain intent routing), and `score` (0–3 chunk relevance rubric) questions via `client.decisions.create(...)` wrapped cleanly for async execution with configurable thresholds.
- **Added an offline `MockDecisionEngine` and factory (`src/rag/llm/factory.py`):** Enables deterministic, zero-network testing whenever `DECISION_BACKEND=mock`.

## Files Created / Modified
- [src/rag/config.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/config.py) — Updated default OpenRouter model strings to `google/gemini-4-hydrogen` (planner) and `google/gemini-3.8-flash` (drafter/fast).
- [.env.example](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.env.example) — Synced default OpenRouter model placeholders.
- [Phased Implementation Plan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/Phased Implementation Plan.md) — Synced Sprint 0 default model strings to match System Design.
- [src/rag/llm/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/llm/__init__.py) — Package exports for LLM clients, protocols, and factory.
- [src/rag/llm/protocols.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/llm/protocols.py) — `IntentResult`, `ChunkGrade`, `SufficiencyResult`, `SafetyCheckResult`, and `@runtime_checkable` Protocols.
- [src/rag/llm/openrouter_client.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/llm/openrouter_client.py) — `build_openrouter_llm`, `resolve_openrouter_model`, `invoke_structured`, and `ainvoke_structured`.
- [src/rag/llm/gemini_decision.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/llm/gemini_decision.py) — `GeminiDecisionEngine` backed by `google.genai.Client(..., http_options={"api_version": "v1beta"}).decisions.create(...)`.
- [src/rag/llm/factory.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/llm/factory.py) — `MockDecisionEngine` and `create_decision_engine(settings)` factory.
- [tests/rag/test_llm_clients.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_llm_clients.py) — 9 offline unit tests covering tier resolution, OpenRouter headers, structured invocation error wrapping, `noul`/`choice`/`score` parsing and thresholds, and Protocol compliance.
- [tests/rag/test_config_and_schemas.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_config_and_schemas.py) — Updated default model assertions to match `google/gemini-4-hydrogen` and `google/gemini-3.8-flash`.

## How It Works (Quick Flow)
```mermaid
flowchart LR
    CFG["RagSettings"] --> OR["build_openrouter_llm(tier)\nplanner: gemini-4-hydrogen\ndrafter/fast: gemini-3.8-flash"]
    CFG --> FAC["create_decision_engine(settings)"]
    FAC -->|"decision_backend=gemini"| GEM["GeminiDecisionEngine\ngoogle-genai v1beta decisions.create\n(noul / choice / score)"]
    FAC -->|"decision_backend=mock"| MOCK["MockDecisionEngine\n(Offline deterministic CI)"]
```
1. Generative nodes (`query_planner`, `response_drafter`, `direct_answer`) request a tiered `ChatOpenAI` instance from `build_openrouter_llm(settings, tier)` and invoke Pydantic-typed responses through `invoke_structured` / `ainvoke_structured`.
2. Decision nodes (`intent_understand`, `context_grader`, `response_validator`) depend only on the `IntentClassifier`, `ContextGrader`, and `SafetyDecisionChecker` Protocols, which are satisfied by both `GeminiDecisionEngine` and `MockDecisionEngine`.

## Verification & Test Results
- `uv run pytest tests/rag/test_llm_clients.py tests/rag/test_config_and_schemas.py -v` → **23 passed, 0 failed** (9 Sprint 1 tests + 14 Sprint 0 tests; 1.33s, zero live API calls).

## How You Can Review / Test It Locally
Run the Sprint 1 test suite offline:
```bash
uv run pytest tests/rag/test_llm_clients.py -v
```
Run all RAG tests together:
```bash
uv run pytest tests/rag/ -v
```

## Ready for Next Sprint?
- [x] Updated default models (`google/gemini-4-hydrogen`, `google/gemini-3.8-flash`, `gemini-decision-1`) synced across `config.py`, `.env.example`, plan, and tests.
- [x] OpenRouter tiered client factory + structured output helpers implemented and unit-tested.
- [x] `GeminiDecisionEngine` (`noul`, `choice`, `score`) + `MockDecisionEngine` + `create_decision_engine` implemented behind `@runtime_checkable` Protocols.
- [x] Zero live API calls required during `pytest`.
- **Notes for Sprint 2 & Later Sprints:**
  - All future sprints should read model names from `RagSettings` (`openrouter_planner_model="google/gemini-4-hydrogen"`, `openrouter_drafter_model="google/gemini-3.8-flash"`, `openrouter_fast_model="google/gemini-3.8-flash"`, `decision_model="gemini-decision-1"`).
  - Sprint 4 graph nodes can inject `MockDecisionEngine` directly (or set `DECISION_BACKEND=mock`) for deterministic end-to-end LangGraph tests.
