# Sections 4.1 & 4.2 — Qdrant Collection Design & Doc-Type Chunking Test Results Log

- **Timestamp:** 2026-12-04 20:26 EST
- **Implementations:**
  - Section 4.1: [qdrant_collection.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/qdrant_collection.py)
  - Section 4.2: [chunking.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/chunking.py)
- **Generated Schema Artifact:** [collection_schema.json](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/logs/collection_schema.json)
- **Test Suite:** [test_qdrant_chunking.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/test_qdrant_chunking.py)
- **Command:** `uv run pytest -v tests/test_qdrant_chunking.py`
- **Outcome:** **7 passed, 0 failed** in `8.79s` (60/60 across full repository suite)

---

## 1. Real Rawdata Chunking Metrics (All 5 Document Types)

| `doc_type` | `source_authority` | Dataset / Scope | Input Docs | Output Chunks | Max Token Est. | Key Behavior Verified | Status |
|---|---|---|---|---|---|---|---|
| `recall` | `official_safety` | `FLAT_RCL_POST_2010.zip` (full in-scope) | `1,351` | **`1,351`** | `374` | All 1,351 in-scope recalls fit ≤ 600 tokens; > 600-token 2-chunk semantic split (`defect_consequence` + intact `official_remedy`) & DND/ParkOutside header flags verified in unit tests | PASS |
| `tsb` | `dealer_bulletin` | `TSBS_RECEIVED_2025-2026.zip` (50k sample) | `395` | **`396`** | `558` | **394 / 395 (99.7%)** atomic; `1` long TSB split into `2` sentence-boundary overlap windows with repeated header | PASS |
| `complaint` | `owner_report` | `COMPLAINTS_RECEIVED_2025-2026.zip` (5k sample) | `1,385` | **`1,385`** | `532` | **100%** atomic per `ODINO`; mileage omitted on **1,186 / 1,385 (85.6%)** null/invalid rows (matches plan's 85.3%) | PASS |
| `investigation` | `official_safety` | `FLAT_INV.zip` (full in-scope) | `116` | **`171`** | `597` | Long summaries cleanly split into `100` sentence-boundary 80-token overlap windows with repeated header (`max_tok = 597 ≤ 600`) | PASS |
| `dtc` | `diagnostic_ref` | `obdex_generic.min.json` (500 sample) | `500` | **`500`** | `288` | **100%** atomic diagnostic cards using OBDex `.en` fields + SAE J2012 header | PASS |

---

## 2. Verbatim `pytest -v tests/test_qdrant_chunking.py` Output

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /home/nilanhome/Documents/Projects/AutomotiveRAG/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/nilanhome/Documents/Projects/AutomotiveRAG
configfile: pyproject.toml
collecting ...
collected 7 items

tests/test_qdrant_chunking.py::test_collection_schema_and_authority_mapping PASSED [ 14%]
tests/test_qdrant_chunking.py::test_chunk_recall_atomic_and_semantic_split PASSED [ 28%]
tests/test_qdrant_chunking.py::test_chunk_tsb_atomic_and_overlap_window PASSED [ 42%]
tests/test_qdrant_chunking.py::test_chunk_complaint_header_mileage_omission PASSED [ 57%]
tests/test_qdrant_chunking.py::test_chunk_investigation_header_and_overlap PASSED [ 71%]
tests/test_qdrant_chunking.py::test_chunk_dtc_atomic_card PASSED         [ 85%]
tests/test_qdrant_chunking.py::test_real_all_5_doc_types_chunking PASSED [100%]

============================== 7 passed in 8.79s ===============================
```
