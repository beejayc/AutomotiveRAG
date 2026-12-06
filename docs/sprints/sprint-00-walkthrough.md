# Sprint 0 Walkthrough — Foundation, Config, Schemas & Security Hygiene

## What Was Built (Plain English)
- **Created the new `src/rag/` backend package** alongside the existing `src/ingestion/` pipeline and registered all runtime dependencies (FastAPI, LangGraph, `google-genai`, `langchain-openai`, Presidio, Langfuse, Postgres, SlowAPI) in `pyproject.toml` and `uv.lock` without breaking any ingestion code.
- **Built typed, fail-fast configuration (`RagSettings`)** using `pydantic-settings` where every API key and database URL is stored as a `SecretStr` (automatically masked in logs/`repr()`) and validated at startup when `APP_ENV=production`.
- **Defined all Pydantic data contracts (`src/rag/schemas.py`)** including `ChatResponse` (with `human_summary` guaranteed as the first serialized field), strict 4-tier source authority separation (`EvidenceByAuthority` with `owner_report.is_unverified = True`), `EvidenceItem` doc-type/authority validation, and admin metrics schemas.
- **Defined the shared LangGraph state (`AgentState`)** in `src/rag/state.py` with `raw_context: Annotated[list[EvidenceItem], operator.add]` ready for parallel `Send()` sub-query fan-out in Sprint 4.
- **Hardened repository secret hygiene** by adding a clean placeholder-only `.env.example`, creating `.dockerignore` to exclude `.env*`, data, tests, and frontend assets from backend containers, and verifying `.gitignore` blocks all real `.env` files.

## Files Created / Modified
- [pyproject.toml](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/pyproject.toml) — Added `src/rag` to wheel packages and installed all Phase 1 RAG runtime dependencies.
- [uv.lock](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/uv.lock) — Updated locked dependency graph with all new runtime packages (`google-genai==3.7.0`, `langgraph==1.2.25`, `presidio-analyzer==2.2.366`, etc.).
- [.env.example](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.env.example) — Safe environment template with empty placeholders for all API keys, model IDs, and feature flags.
- [.dockerignore](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/.dockerignore) — Excludes `.env*`, `.git`, `.venv`, `dataset/`, `data/`, `logs/`, `tests/`, `frontend/`, and caches from Docker build contexts.
- [src/rag/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/__init__.py) — Package entrypoint exporting settings, schemas, and `AgentState`.
- [src/rag/config.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/config.py) — `RagSettings` (`SecretStr`, `validate_production_secrets()`, default model routing) and re-exported PoC/Qdrant constants from `src/ingestion/`.
- [src/rag/schemas.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/schemas.py) — All Pydantic request/response, evidence, query-plan, guardrail, and metrics models.
- [src/rag/state.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/state.py) — `AgentState(TypedDict)` for the 9-node LangGraph workflow.
- [tests/rag/test_config_and_schemas.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_config_and_schemas.py) — 14 unit tests verifying `SecretStr` masking, production validation, `human_summary` field ordering, `EvidenceItem` authority checks, `AgentState` reducer, and `.gitignore`/`.dockerignore`/`.env.example` hygiene.

## How It Works (Quick Flow)
```mermaid
flowchart LR
    ENV[".env / Runtime Env Vars"] --> CFG["src/rag/config.py\nRagSettings (SecretStr)"]
    ING["src/ingestion/\nPoC & Qdrant Constants"] --> CFG
    CFG --> SCH["src/rag/schemas.py\nChatResponse / EvidenceItem / SubQuery"]
    SCH --> STATE["src/rag/state.py\nAgentState (operator.add reducer)"]
```
1. `RagSettings` loads environment variables safely via `pydantic-settings`, masking secrets automatically and importing canonical PoC/Qdrant constants (`TARGET_OEMS`, `COLLECTION_NAME`, `DOC_TYPE_AUTHORITY_MAP`) from `src/ingestion/` so there is a single source of truth.
2. `schemas.py` enforces data integrity at the boundary: `EvidenceItem` validates both valid values and that `source_authority` matches `DOC_TYPE_AUTHORITY_MAP[doc_type]`, and `ChatResponse` guarantees `human_summary` is always the first JSON key.
3. `state.py` defines `AgentState` using `Annotated[list[EvidenceItem], operator.add]` on `raw_context` so parallel retrieval workers can safely append results without overwriting each other.

## Verification & Test Results
- `uv run pytest tests/rag/test_config_and_schemas.py -v` → **14 passed, 0 failed** (0.19s)
- `uv run pytest tests/ -v` → **79 passed, 0 failed** (14 Sprint 0 tests + 65 existing ingestion regression tests; 74.52s)

## How You Can Review / Test It Locally
Run the Sprint 0 test suite (fast, completely offline):
```bash
uv run pytest tests/rag/test_config_and_schemas.py -v
```
Or inspect the serialized `ChatResponse` key order and secret masking directly:
```bash
uv run python -c "from rag.config import RagSettings; s = RagSettings(_env_file=None, openrouter_api_key='test-secret'); print(s)"
```

## Ready for Next Sprint?
- [x] `pyproject.toml` updated with `src/rag` and all runtime dependencies (`uv sync` clean).
- [x] `.env.example`, `.dockerignore` created and `.gitignore` verified to block `.env` / `.env*`.
- [x] `src/rag/config.py`, `src/rag/schemas.py`, `src/rag/state.py` implemented per spec.
- [x] All 14 new Sprint 0 tests and 65 existing ingestion tests pass (79/79 total).
- **Notes for Sprint 1:**
  - `google-genai==3.7.0` and `langchain-openai==1.8.7` are installed and ready for the hybrid LLM & `gemini-decision-1` client layer.
  - Default OpenRouter model IDs in `RagSettings` match the Sprint 0 spec (`google/gemini-2.5-pro`, `google/gemini-2.5-flash`, `google/gemini-2.5-flash-lite`) and can be overridden anytime via `.env` (`OPENROUTER_PLANNER_MODEL`, `OPENROUTER_DRAFTER_MODEL`, `OPENROUTER_FAST_MODEL`).
