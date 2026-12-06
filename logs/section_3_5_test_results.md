# Section 3.5 — Conditional Smart Casing & 2-Stage PII Redaction Test Results Log

- **Timestamp:** 2026-12-04 20:15 EST
- **Implementation:** [text_cleaning.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/text_cleaning.py)
- **Test Suite:** [test_text_cleaning.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/test_text_cleaning.py)
- **Sample Audit Artifact:** [pii_redaction_report.json](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/logs/pii_redaction_report.json)
- **Commands:** `uv run pytest -v tests/test_text_cleaning.py` and `uv run pytest -q`
- **Outcome:** **7 passed, 0 failed** in `0.58s` (`test_text_cleaning.py`); **53 passed, 0 failed** in `24.35s` (full suite Sections 3.1–3.5)

---

## 1. Real Rawdata Verification Metrics

| Verification Check | Result | Target (from `dataingestplan.md` §3.5 & §7) | Status |
|---|---|---|---|
| **2025–2026 Complaints Conditional Smart Casing** (`5,286` ODINOs from 20k raw sample) | **45 / 5,286 (0.85%)** smart-cased; **99.15%** already mixed-case left untouched | Apply ONLY when `uppercase_alpha_ratio > 0.80` (~99% mixed-case untouched) | PASS |
| **Investigations Conditional Smart Casing** (`131` actions from 5k historical sample) | **40 / 131 (30.5%)** ALL-CAPS summaries cleanly sentence-cased while preserving acronyms/IDs | Fix ALL-CAPS Investigation summaries | PASS |
| **2-Stage PII Redaction Counts** (`5,286` ODINOs scanned) | `142` narratives redacted: `ADDRESS=111`, `PERSON=30`, `PHONE=23`, `EMAIL=1` | Redact emails, phones, 17-char VINs, addresses/IDs, and `PERSON` names | PASS |
| **Independent Zero-PII-Leakage Audit** (§7 Gate 1) | **`{}` (0 raw emails, 0 phones, 0 17-char VINs remaining)** | **0** raw emails, phone numbers, or 17-char VINs | PASS |
| **Consumer PII Column Scrubbing** | `city` and `dealer_tel` dropped from Gold records; `vehicle_operator` preserved | Drop `CITY` & `DEALER_TEL`; retain non-PII `VEHICLE_OPERATOR` | PASS |
| **Audit Artifact Generation** | Emitted [pii_redaction_report.json](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/logs/pii_redaction_report.json) | Emit `pii_redaction_report.json` with counts & redacted samples | PASS |

---

## 2. Verbatim `pytest -v tests/test_text_cleaning.py` Output

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /home/nilanhome/Documents/Projects/AutomotiveRAG/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/nilanhome/Documents/Projects/AutomotiveRAG
configfile: pyproject.toml
collecting ...
collected 7 items

tests/test_text_cleaning.py::test_smart_case_leaves_mixed_case_untouched PASSED [ 14%]
tests/test_text_cleaning.py::test_smart_case_fixes_all_caps_and_preserves_acronyms_and_ids PASSED [ 28%]
tests/test_text_cleaning.py::test_stage1_regex_pii_redaction_and_zero_leakage PASSED [ 42%]
tests/test_text_cleaning.py::test_stage2_redacts_person_and_preserves_automotive_entities PASSED [ 57%]
tests/test_text_cleaning.py::test_clean_complaint_records_drops_city_dealer_tel_and_emits_report PASSED [ 71%]
tests/test_text_cleaning.py::test_real_complaints_sample_pii_redaction_and_zero_leakage PASSED [ 85%]
tests/test_text_cleaning.py::test_real_investigations_conditional_smart_casing PASSED [100%]

============================== 7 passed in 0.58s ===============================
```

## 3. Full Pipeline Regression (`uv run pytest -q`, Sections 3.1–3.5)

```text
.....................................................                    [100%]
53 passed in 24.35s
```
