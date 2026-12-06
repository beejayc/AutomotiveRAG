# Sprint 2 Walkthrough — Qdrant Hybrid Retriever & vPIC VIN Client

## What Was Built (Plain English)
- **Defined the pluggable retrieval protocol and registry (`src/rag/retrieval/base.py`):** Created a runtime-checkable `RetrieverAdapter` protocol and `RetrieverRegistry` so v1 adapters (`qdrant_hybrid`, `vpic_vin`) and the future Phase 2 `knowledge_graph` adapter plug into the exact same interface with zero LangGraph rewrites.
- **Built the Qdrant Hybrid Retriever (`src/rag/retrieval/qdrant_hybrid.py`):** Translates `SubQuery` fields (`doc_types`, `vehicle_keys`, `makes`, `models`, `years`, `dtc_codes`, `campaign_ids`) into Qdrant `MatchAny` payload filters matching `automotive_safety_v1`, executes dense (`BAAI/bge-base-en-v1.5`) + sparse (`Qdrant/bm25`) prefetch with RRF fusion, and maps results to typed `EvidenceItem` objects while preserving `do_not_drive` and `park_outside` flags.
- **Added lazy-loaded CPU `QueryEmbedder`:** Loads `fastembed.TextEmbedding` and `fastembed.SparseTextEmbedding` only on first use and accepts an injected mock embedder for instant offline tests.
- **Built the runtime NHTSA vPIC VIN Decoder (`src/rag/retrieval/vpic_vin.py`):** Validates 17-character VINs (rejecting `I`, `O`, `Q`), queries NHTSA's `DecodeVinValues` REST API via `httpx.AsyncClient(timeout=5.0)`, canonicalizes the decoded vehicle through `src/ingestion/canonicalizer.py` (`canonicalize_vpic_record`), checks Phase 1 PoC scope (`2018–2026`, 8 target OEMs), and handles timeouts/HTTP errors gracefully without ever echoing the raw 17-character VIN into response text.

## Files Created / Modified
- [src/rag/retrieval/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/__init__.py) — Package exports for retrieval adapters, embedder, filter builder, and VIN helpers.
- [src/rag/retrieval/base.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/base.py) — `RetrieverAdapter` protocol and `RetrieverRegistry`.
- [src/rag/retrieval/qdrant_hybrid.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/qdrant_hybrid.py) — `QueryEmbedder`, `QueryEmbedderProtocol`, `build_qdrant_filter`, and `QdrantHybridRetriever`.
- [src/rag/retrieval/vpic_vin.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/retrieval/vpic_vin.py) — `VPICVinRetriever`, `VinDecodeResult`, `is_valid_vin`, and `extract_vin`.
- [tests/rag/test_retrieval.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_retrieval.py) — 8 offline unit tests covering filter building, Qdrant RRF prefetch + urgent flag preservation, valid/out-of-scope/invalid/timeout VIN lookups, and `RetrieverRegistry`.

## How It Works (Quick Flow)
```mermaid
flowchart LR
    SQ["SubQuery\n(datasource + filters)"] --> REG["RetrieverRegistry"]
    REG -->|"qdrant_hybrid"| QH["QdrantHybridRetriever\nDense BGE + Sparse BM25\nRRF Fusion + Payload Filters"]
    REG -->|"vpic_vin"| VP["VPICVinRetriever\nNHTSA vPIC REST -> canonicalize_vpic_record\n+ PoC Scope Check"]
    QH --> EV["list[EvidenceItem]"]
    VP --> EV
```
1. Each `SubQuery` specifies a `datasource` (`qdrant_hybrid` or `vpic_vin`), which `RetrieverRegistry.get(datasource)` routes to the registered adapter.
2. `QdrantHybridRetriever` embeds the query with `QueryEmbedder` (dense + BM25 sparse), applies `build_qdrant_filter(sub_query)` to both prefetches and the top-level query, runs `Fusion.RRF` against `automotive_safety_v1`, and normalizes points into `EvidenceItem` objects.
3. `VPICVinRetriever` validates the 17-character VIN locally first, calls NHTSA vPIC asynchronously, canonicalizes `(Make, Model, Series, ModelYear)` via the shared ingestion canonicalizer into `MAKE|MODEL|YEAR`, and verifies whether the vehicle falls inside Phase 1 PoC scope.

## Verification & Test Results
- `uv run pytest tests/rag/test_retrieval.py -v` → **8 passed, 0 failed** (0.79s, 100% offline)
- `uv run pytest tests/rag/ -v` → **31 passed, 0 failed** (8 Sprint 2 + 9 Sprint 1 + 14 Sprint 0; 1.52s)

## How You Can Review / Test It Locally
Run the Sprint 2 test suite offline:
```bash
uv run pytest tests/rag/test_retrieval.py -v
```
Run all RAG tests together:
```bash
uv run pytest tests/rag/ -v
```

## Ready for Next Sprint?
- [x] `RetrieverAdapter` protocol and `RetrieverRegistry` implemented (Phase 2 Graph ready).
- [x] `QdrantHybridRetriever` matches `automotive_safety_v1` schema (`dense`, `sparse`, RRF, payload indexes) and preserves `do_not_drive` / `park_outside`.
- [x] `VPICVinRetriever` validates VINs, reuses `ingestion.canonicalizer.canonicalize_vpic_record`, checks PoC scope, and handles timeouts gracefully.
- [x] All 8 new tests and 31 total RAG tests pass offline.
- **Notes for Sprint 3 & Sprint 4:**
  - `VPICVinRetriever` exposes both `decode_vin(vin) -> VinDecodeResult` (ideal for `intent_understand` / `query_planner` to resolve `active_vehicle` and `in_poc_scope`) and `retrieve(sub_query) -> list[EvidenceItem]` (for `RetrieverRegistry` / `Send()` fan-out).
  - `QdrantHybridRetriever.from_settings(settings)` is ready for FastAPI lifespan wiring in Sprint 5.
