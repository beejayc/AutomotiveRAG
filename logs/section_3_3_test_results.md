# Section 3.3 — Canonical Entity Resolution Test Results Log

- **Timestamp:** 2026-12-04 19:52 EST
- **Implementation:** [canonicalizer.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/canonicalizer.py)
- **Test Suite:** [test_canonicalizer.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/test_canonicalizer.py) (+ regression tests in `test_bronze.py` & `test_parsers.py`)
- **Command:** `uv run pytest -v`
- **Outcome:** **38 passed, 0 failed** in `15.99s` (22 new Section 3.3 tests + 16 regression tests from Sections 3.1 & 3.2)

---

## 1. Real Rawdata Verification Metrics

| Verification Check | Result | Target (from `dataingestplan.md` §3.3) | Status |
|---|---|---|---|
| **`INV → RCL` Campaign ID Join Rate (PoC Scope)** | Raw: **14 / 49 (28.6%)** → Normalized: **49 / 49 (100.0%)** | Lift 28.6% → 100.0% (Gate ≥ 98%) | PASS |
| **Investigation `inv_type` & `status` Derivation** | 100% mapped across in-scope rows: `PE=861, DP=641, EA=445, RQ=266, AQ=61`; `OPEN=638, CLOSED=1636` | Valid 11-type prefix + `CDATE` nullability | PASS |
| **OBDex SAE J2012 DTC Taxonomy Coverage** | **9,533 / 9,533 (100.0%)** classified (`Powertrain=7355, Network=1229, Chassis=626, Body=323`) | Deterministic chars 1–3 taxonomy | PASS |
| **EPA EV-Variant Guard (`atvType == "EV"`)** | **814** unique in-scope `vehicle_key`s; **17** EV keys cleanly separated (e.g. `CHEVROLET|BLAZER EV|2024`, `EQUINOX EV`, `SILVERADO EV` separate from ICE `BLAZER`) | Guard `BLAZER EV`, `EQUINOX EV`, `SILVERADO EV` | PASS |
| **Runtime vPIC `(Model + Series)` & `ErrorCode`** | `Silverado` + `Series="1500"` (`ErrorCode="6"`) → `CHEVROLET|SILVERADO 1500|2023`; fatal `"1,7,400"` rejected | Shared canonicalizer with vPIC | PASS |

---

## 2. Verbatim `pytest -v` Output

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /home/nilanhome/Documents/Projects/AutomotiveRAG/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/nilanhome/Documents/Projects/AutomotiveRAG
configfile: pyproject.toml
testpaths: tests
collected 38 items

tests/test_bronze.py::test_create_and_verify_bronze_snapshot PASSED      [  2%]
tests/test_bronze.py::test_bronze_snapshot_is_immutable_by_default PASSED [  5%]
tests/test_bronze.py::test_verify_bronze_snapshot_detects_tampering_and_missing PASSED [  7%]
tests/test_bronze.py::test_real_rawdata_subset_manifest_and_line_counts PASSED [ 10%]
tests/test_canonicalizer.py::test_canonicalize_make[FORD MOTOR COMPANY-FORD] PASSED [ 13%]
tests/test_canonicalizer.py::test_canonicalize_make[ford motor co.-FORD] PASSED [ 15%]
tests/test_canonicalizer.py::test_canonicalize_make[KIA MOTOR-KIA] PASSED [ 18%]
tests/test_canonicalizer.py::test_canonicalize_make[Kia America, Inc.-KIA] PASSED [ 21%]
tests/test_canonicalizer.py::test_canonicalize_make[Honda (American Honda Motor Co.)-HONDA] PASSED [ 23%]
tests/test_canonicalizer.py::test_canonicalize_make[TOYOTA MOTOR NORTH AMERICA-TOYOTA] PASSED [ 26%]
tests/test_canonicalizer.py::test_canonicalize_make[Chevrolet-CHEVROLET] PASSED [ 28%]
tests/test_canonicalizer.py::test_canonicalize_make[Tesla, Inc.-TESLA] PASSED [ 31%]
tests/test_canonicalizer.py::test_canonicalize_make[HYUNDAI MOTOR AMERICA-HYUNDAI] PASSED [ 34%]
tests/test_canonicalizer.py::test_canonicalize_make[SUBARU OF AMERICA, INC.-SUBARU] PASSED [ 36%]
tests/test_canonicalizer.py::test_canonicalize_make[-None] PASSED        [ 39%]
tests/test_canonicalizer.py::test_canonicalize_make[None-None] PASSED    [ 42%]
tests/test_canonicalizer.py::test_canonicalize_model_punctuation_and_spacing PASSED [ 44%]
tests/test_canonicalizer.py::test_canonicalize_model_epa_ev_guard PASSED [ 47%]
tests/test_canonicalizer.py::test_canonicalize_vehicle_and_vpic_merge PASSED [ 50%]
tests/test_canonicalizer.py::test_canonicalize_component PASSED          [ 52%]
tests/test_canonicalizer.py::test_canonicalize_campaign_id PASSED        [ 55%]
tests/test_canonicalizer.py::test_derive_investigation_fields PASSED     [ 57%]
tests/test_canonicalizer.py::test_derive_dtc_taxonomy PASSED             [ 60%]
tests/test_canonicalizer.py::test_real_inv_to_rcl_normalized_join_rate PASSED [ 63%]
tests/test_canonicalizer.py::test_real_obdex_all_9533_dtc_taxonomy PASSED [ 65%]
tests/test_canonicalizer.py::test_real_epa_ev_guard_vehicle_keys PASSED  [ 68%]
tests/test_parsers.py::test_parse_yyyymmdd_valid_and_invalid PASSED      [ 71%]
tests/test_parsers.py::test_parse_event_date_fallback PASSED             [ 73%]
tests/test_parsers.py::test_parse_mileage_rules PASSED                   [ 76%]
tests/test_parsers.py::test_parse_model_year_and_bool_yn PASSED          [ 78%]
tests/test_parsers.py::test_ragged_quotes_and_cp1252_fallback PASSED     [ 81%]
tests/test_parsers.py::test_column_count_assertion_raises PASSED         [ 84%]
tests/test_parsers.py::test_product_type_and_scope_filtering_before_dedup PASSED [ 86%]
tests/test_parsers.py::test_sample_real_recalls_parse_and_parquet PASSED [ 89%]
tests/test_parsers.py::test_sample_real_complaints_parse_and_parquet PASSED [ 92%]
tests/test_parsers.py::test_sample_real_tsbs_parse_and_parquet PASSED    [ 94%]
tests/test_parsers.py::test_sample_real_investigations_parse_and_parquet PASSED [ 97%]
tests/test_parsers.py::test_sample_real_quarterly_reports_epa_and_obdex PASSED [100%]

============================= 38 passed in 15.99s ==============================
```
