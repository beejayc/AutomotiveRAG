# Section 3.4 — Fan-in Deduplication Test Results Log

- **Timestamp:** 2026-12-04 20:09 EST
- **Implementation:** [dedup.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/dedup.py)
- **Test Suite:** [test_dedup.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/test_dedup.py)
- **Command:** `uv run pytest -v tests/test_dedup.py` (plus full suite: 46/46 passing)
- **Outcome:** **8 passed, 0 failed** in `8.07s` (full suite: **46 passed, 0 failed**)

---

## 1. Real Rawdata Fan-in Deduplication Metrics

| Dataset | Scope / Sample | Input Rows (In-Scope) | Output Deduplicated Records | Fan-in Ratio | Key Observed Properties | Status |
|---|---|---|---|---|---|---|
| **Recalls** (`FLAT_RCL_POST_2010.zip`) | Full in-scope (MY 2018–2026, 8 OEMs, `RCLTYPECD='V'`) | `26,173` | **`1,351`** unique `campaign_id`s | **19.37×** | `18` `do_not_drive`, `41` `park_outside`, 100% unique `campaign_id` | PASS |
| **Complaints** (`COMPLAINTS_RECEIVED_2025-2026.zip`) | 20k raw sample (`PROD_TYPE='V'` pre-filter) | `7,540` | **`5,286`** unique `ODINO`s | **1.43×** | `1,579` (`29.9%`) multi-component `ODINO`s collapsed; `cmpl_ids[]` preserved | PASS |
| **TSBs** (`TSBS_RECEIVED_2025-2026.zip`) | 50k raw sample (MY 2018–2026, 8 OEMs) | `7,103` | **`395`** unique `nhtsa_id`s | **17.98×** | Deterministic `pdf_url` verified (e.g. `https://static.nhtsa.gov/odi/tsbs/2024/MC-11011217-0001.pdf`) | PASS |
| **Investigations** (`FLAT_INV.zip`) | Full in-scope (MY 2018–2026, 8 OEMs) | `2,274` | **`116`** unique `action_number`s | **19.60×** | `41` actions linked to normalized `YY[VECT]-NNN` recalls (matches plan est. 114–150) | PASS |

---

## 2. Verbatim `pytest -v tests/test_dedup.py` Output

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /home/nilanhome/Documents/Projects/AutomotiveRAG/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/nilanhome/Documents/Projects/AutomotiveRAG
configfile: pyproject.toml
collecting ...
collected 8 items

tests/test_dedup.py::test_deduplicate_complaints_filters_prod_type_and_groups_by_odino PASSED [ 12%]
tests/test_dedup.py::test_deduplicate_recalls_filters_rcltype_and_aggregates_arrays PASSED [ 25%]
tests/test_dedup.py::test_deduplicate_tsbs_groups_by_nhtsa_id_and_computes_pdf_url PASSED [ 37%]
tests/test_dedup.py::test_deduplicate_investigations_normalizes_linked_campaigns PASSED [ 50%]
tests/test_dedup.py::test_real_recalls_fan_in_dedup PASSED               [ 62%]
tests/test_dedup.py::test_real_complaints_sample_fan_in_dedup PASSED     [ 75%]
tests/test_dedup.py::test_real_tsbs_sample_fan_in_dedup PASSED           [ 87%]
tests/test_dedup.py::test_real_investigations_fan_in_dedup PASSED        [100%]

============================== 8 passed in 8.07s ===============================
```
