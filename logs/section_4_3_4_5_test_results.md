# Sections 4.3, 4.4 & 4.5 — Dual-Vector Prep, Point IDs & Qdrant Sizing Test Results Log

- **Timestamp:** 2026-12-04 20:41 EST
- **Implementations:**
  - Embedding Config: [config.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/config.py) (`EmbeddingConfig`: default `fastembed` `BAAI/bge-base-en-v1.5` 768-dim; deployment switch `EmbeddingConfig.for_gemini_deployment()` → `gemini-embedding-001` 768-dim)
  - Dual-Vector Prep, Point IDs, Parquet & Sizing: [vectorization.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/vectorization.py)
- **Test Suite:** [test_vectorization.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/test_vectorization.py)
- **Command:** `uv run pytest -v tests/test_vectorization.py`
- **Outcome:** **4 passed, 0 failed** in `8.82s` (64/64 across full repository suite)

---

## 1. Real Rawdata & Sizing Verification Metrics

| Verification Check | Result | Target (from `dataingestplan.md` §4.3–4.5) | Status |
|---|---|---|---|
| **Default Dense Embedding Config** | `dense_provider='fastembed'`, `dense_model='BAAI/bge-base-en-v1.5'`, `dense_dim=768`, `sparse_model='Qdrant/bm25'` | Default BAAI/bge FastEmbed | PASS |
| **Deployment Gemini Switch** | `EmbeddingConfig.for_gemini_deployment()` → `dense_provider='gemini'`, `dense_model='gemini-embedding-001'`, `dense_dim=768` | Config-driven reindex with Gemini API | PASS |
| **Complaint BM25 Cross-Reference Extraction** (`5,286` 2025–2026 ODINOs) | **95** complaints with extracted DTC codes; **629** complaints with extracted & normalized Recall IDs (`YY[VECT]-NNN` + 9-char) | Populate `dtc_codes[]`, `campaign_ids[]` & `text_sparse` | PASS |
| **Deterministic Point IDs & Parquet Export** | 100% unique `uuid5(DNS, "{doc_type}:{source_id}:{chunk_index}")`; round-trip ZSTD `qdrant_points.parquet` with 768-dim dense + sparse BM25 + 0 PII leaks | Idempotent upserts & Zero-PII Gate | PASS |
| **Qdrant Cloud Free Tier Sizing (`int8`)** | `120k pts` → **327.89 MB** (`87.89` dense + `100.0` sparse + `140.0` payload/HNSW); `145k pts` → **396.20 MB** | ≤ 750 MB safe gate (inside 1 GB Free Tier) | PASS |

---

## 2. Verbatim `pytest -v tests/test_vectorization.py` Output

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /home/nilanhome/Documents/Projects/AutomotiveRAG/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/nilanhome/Documents/Projects/AutomotiveRAG
configfile: pyproject.toml
collecting ...
collected 4 items

tests/test_vectorization.py::test_embedding_config_defaults_and_gemini_switch PASSED [ 25%]
tests/test_vectorization.py::test_bm25_exact_token_enrichment_all_5_doc_types PASSED [ 50%]
tests/test_vectorization.py::test_deterministic_point_id_and_volume_filter_and_ram_sizing PASSED [ 75%]
tests/test_vectorization.py::test_real_end_to_end_qdrant_points_parquet PASSED [100%]

============================== 4 passed in 8.82s ===============================
```
