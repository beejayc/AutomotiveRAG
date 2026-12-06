"""Tests for Section 3.5: Conditional Smart Casing & 2-Stage PII Redaction."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingestion.config import DEFAULT_RAWDATA_DIR
from ingestion.dedup import deduplicate_complaints, deduplicate_investigations
from ingestion.parsers import parse_complaints, parse_investigations
from ingestion.text_cleaning import (
    audit_zero_pii_leakage,
    clean_and_redact_text,
    clean_complaint_records,
    emit_pii_redaction_report,
    redact_pii_stage1,
    redact_pii_stage2,
    smart_case,
    uppercase_alpha_ratio,
)


# ---------------------------------------------------------------------------
# Unit tests: Conditional Smart Casing
# ---------------------------------------------------------------------------


def test_smart_case_leaves_mixed_case_untouched() -> None:
    mixed = "While driving my 2023 Honda CR-V on I-95, the ABS and ADAS warnings turned on."
    assert uppercase_alpha_ratio(mixed) <= 0.80
    out, changed = smart_case(mixed)
    assert changed is False
    assert out == mixed


def test_smart_case_fixes_all_caps_and_preserves_acronyms_and_ids() -> None:
    all_caps = (
        "THE ABS, ESC, AWD, HVAC, OBD, VIN, SRS, LED, EV, ADAS AND AEB LIGHTS CAME ON. "
        "DEALER FOUND DTC P0301 AND LINKED RECALL 24V-031 UNDER PE24001. I STOPPED SAFELY."
    )
    assert uppercase_alpha_ratio(all_caps) > 0.80
    out, changed = smart_case(all_caps)
    assert changed is True
    assert out is not None

    for preserved in ("ABS", "ESC", "AWD", "HVAC", "OBD", "VIN", "SRS", "LED", "EV", "ADAS", "AEB", "P0301", "24V-031", "PE24001"):
        assert preserved in out
    assert out.startswith("The ABS,")
    assert "Dealer found" in out
    assert "I stopped safely." in out


# ---------------------------------------------------------------------------
# Unit tests: Stage 1 Regex PII Redaction
# ---------------------------------------------------------------------------


def test_stage1_regex_pii_redaction_and_zero_leakage() -> None:
    raw = (
        "Please reach me at owner.test@example.com or (313) 555-0192. "
        "My VIN is 1FTFW1E84MFA12345 (not ELECTROMAGNETICAL). "
        "Address: 1234 Oak Valley Drive, Ann Arbor, MI 48104-1234. "
        "Ref SSN 123-45-6789."
    )
    redacted, counts = redact_pii_stage1(raw)
    assert redacted is not None
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "[REDACTED_VIN]" in redacted
    assert "[REDACTED_ADDRESS]" in redacted
    assert "[REDACTED_ID]" in redacted
    assert "ELECTROMAGNETICAL" in redacted  # 17-letter word is NOT a VIN!

    assert counts["EMAIL"] == 1
    assert counts["PHONE"] == 1
    assert counts["VIN"] == 1
    assert counts["ADDRESS"] == 2  # street address + ZIP+4
    assert counts["ID"] == 1
    assert audit_zero_pii_leakage([redacted]) == {}


# ---------------------------------------------------------------------------
# Unit tests: Stage 2 NER Redaction (Preserves OEMs, Models, States, Highways)
# ---------------------------------------------------------------------------


def test_stage2_redacts_person_and_preserves_automotive_entities() -> None:
    text = (
        "Spoke with John Miller and service advisor Sarah Connor at Ford in Michigan "
        "near Interstate 95 regarding my Toyota Camry and Chevrolet Silverado."
    )
    redacted, person_count, _backend = redact_pii_stage2(text, ner_backend="heuristic")
    assert redacted is not None
    assert person_count == 2
    assert redacted.count("[REDACTED_NAME]") == 2
    assert "John Miller" not in redacted
    assert "Sarah Connor" not in redacted
    # Protected automotive & geo entities must be preserved
    for preserved in ("Ford", "Michigan", "Interstate 95", "Toyota", "Camry", "Chevrolet", "Silverado"):
        assert preserved in redacted


# ---------------------------------------------------------------------------
# Unit tests: Record Cleaning, Consumer PII Column Drop & Audit Artifact
# ---------------------------------------------------------------------------


def test_clean_complaint_records_drops_city_dealer_tel_and_emits_report(tmp_path: Path) -> None:
    records = [
        {
            "odino": "11633472",
            "city": "DETROIT",
            "dealer_tel": "313-555-0100",
            "state_of_incident": "MI",
            "vehicle_operator": "WAYMO LLC",
            "cdescr": (
                "MY NAME IS JOHN SMITH. CALL ME AT 313-555-0199 OR "
                "JOHN.SMITH@EXAMPLE.COM REGARDING VIN 1HGCM82633A004352."
            ),
        },
        {
            "odino": "11633473",
            "city": "AUSTIN",
            "dealer_tel": "512-555-0144",
            "state_of_incident": "TX",
            "vehicle_operator": None,
            "cdescr": "The brake pedal went soft while merging onto Highway 101 in Texas.",
        },
    ]

    cleaned, report = clean_complaint_records(records, ner_backend="heuristic")
    assert len(cleaned) == 2
    for rec in cleaned:
        assert "city" not in rec
        assert "dealer_tel" not in rec

    # Record 0 was ALL-CAPS + had PII -> smart-cased & redacted
    assert "[REDACTED_PHONE]" in cleaned[0]["cdescr"]
    assert "[REDACTED_EMAIL]" in cleaned[0]["cdescr"]
    assert "[REDACTED_VIN]" in cleaned[0]["cdescr"]
    assert cleaned[0]["vehicle_operator"] == "WAYMO LLC"  # non-PII fleet flag preserved

    # Record 1 was mixed-case with no PII -> unchanged
    assert cleaned[1]["cdescr"] == records[1]["cdescr"]

    assert report.total_narratives_scanned == 2
    assert report.smart_cased_count == 1
    assert report.narratives_with_redactions == 1
    assert audit_zero_pii_leakage(r["cdescr"] for r in cleaned) == {}

    report_path = emit_pii_redaction_report(report, tmp_path / "pii_redaction_report.json")
    loaded = json.loads(report_path.read_text(encoding="utf-8"))
    assert loaded["total_narratives_scanned"] == 2
    assert loaded["counts_by_entity"]["EMAIL"] == 1
    assert loaded["counts_by_entity"]["PHONE"] == 1
    assert loaded["counts_by_entity"]["VIN"] == 1


# ---------------------------------------------------------------------------
# Real Rawdata Verification Tests (Section 3.5 Zero-Leakage & Smart Casing)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip").is_file(),
    reason="Real complaints rawdata not present",
)
def test_real_complaints_sample_pii_redaction_and_zero_leakage(tmp_path: Path) -> None:
    raw_rows, _ = parse_complaints(
        DEFAULT_RAWDATA_DIR / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip",
        apply_scope_filter=True,
        max_rows=5000,
    )
    deduped, _ = deduplicate_complaints(raw_rows)
    cleaned, report = clean_complaint_records(deduped, ner_backend="auto")

    assert report.total_narratives_scanned == len(deduped)
    # 99% of 2025-2026 complaints are already mixed-case -> smart_cased_count must be small (<10%)
    assert (report.smart_cased_count / report.total_narratives_scanned) < 0.10
    # Zero PII Leakage Gate (§7 Gate 1)
    assert audit_zero_pii_leakage(r.get("cdescr") for r in cleaned) == {}

    report_path = emit_pii_redaction_report(report, tmp_path / "pii_redaction_report.json")
    assert report_path.is_file()


@pytest.mark.skipif(
    not (DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip").is_file(),
    reason="Real investigations rawdata not present",
)
def test_real_investigations_conditional_smart_casing() -> None:
    raw_rows, _ = parse_investigations(
        DEFAULT_RAWDATA_DIR / "investigations" / "FLAT_INV.zip",
        apply_scope_filter=False,
        max_rows=5000,
    )
    deduped, _ = deduplicate_investigations(raw_rows)
    cased_count = 0
    for rec in deduped:
        text, _counts, was_cased, _backend = clean_and_redact_text(
            rec.get("summary"),
            apply_smart_casing=True,
            apply_pii_redaction=False,
        )
        if was_cased:
            cased_count += 1
            assert text is not None
            assert uppercase_alpha_ratio(text) < 0.50
    # Historical FLAT_INV contains ALL-CAPS summaries (>35%) that smart_case fixes
    assert cased_count >= 10
