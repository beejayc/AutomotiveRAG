"""Sprint 3 release-gate tests: Presidio PII scrubber, urgent banner, and DIY guardrail."""

from __future__ import annotations

import asyncio

import pytest

from rag.guardrails import (
    PresidioPIIScrubber,
    ResponseGuardrailPipeline,
    verify_urgent_advisory_banner,
)
from rag.llm.protocols import SafetyCheckResult
from rag.schemas import EvidenceItem, UrgentAdvisory


@pytest.fixture(scope="module")
def scrubber() -> PresidioPIIScrubber:
    instance = PresidioPIIScrubber()
    assert instance.is_loaded is True
    return instance


# ---------------------------------------------------------------------------
# 1. Zero-PII-Leakage Gate Suite (12 adversarial cases -> 0 raw leaks)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_text", "forbidden_tokens", "expected_placeholder"),
    [
        (
            "My name is Johnathan Miller and my brakes failed on the highway.",
            ["Johnathan Miller"],
            "[REDACTED_NAME]",
        ),
        (
            "Owner Sarah Jenkins reported steering loss at 45 mph.",
            ["Sarah Jenkins"],
            "[REDACTED_NAME]",
        ),
        (
            "Please contact me at driver.alerts@example.com with recall updates.",
            ["driver.alerts@example.com"],
            "[REDACTED_EMAIL]",
        ),
        (
            "Dealer service manager emailed john.doe99@gmail.com yesterday.",
            ["john.doe99@gmail.com"],
            "[REDACTED_EMAIL]",
        ),
        (
            "Call me back at 415-555-0192 regarding my airbag warning light.",
            ["415-555-0192"],
            "[REDACTED_PHONE]",
        ),
        (
            "Phone number on file is (312) 555-8821 for towing dispatch.",
            ["(312) 555-8821", "555-8821"],
            "[REDACTED_PHONE]",
        ),
        (
            "My vehicle VIN is 1FTEW1EP5NFA12345 and it stalled twice.",
            ["1FTEW1EP5NFA12345"],
            "[REDACTED_VIN]",
        ),
        (
            "Complaint references VIN 5YJ3E1EA7MF987654 for battery fire risk.",
            ["5YJ3E1EA7MF987654"],
            "[REDACTED_VIN]",
        ),
        (
            "The car caught fire in my driveway at 742 Evergreen Terrace.",
            ["742 Evergreen Terrace"],
            "[REDACTED_ADDRESS]",
        ),
        (
            "Incident occurred outside 1234 Oak Street near the intersection.",
            ["1234 Oak Street"],
            "[REDACTED_ADDRESS]",
        ),
        (
            "Towed from 500 W Main Ave after sudden loss of propulsion.",
            ["500 W Main Ave"],
            "[REDACTED_ADDRESS]",
        ),
        (
            (
                "Owner Michael Carter (michael.carter@mail.com, 206-555-0144) at "
                "880 Pine Road reported stalling on VIN 2T1BURHE0JC012345 in California."
            ),
            [
                "Michael Carter",
                "michael.carter@mail.com",
                "206-555-0144",
                "880 Pine Road",
                "2T1BURHE0JC012345",
            ],
            "[REDACTED_VIN]",
        ),
    ],
)
def test_zero_pii_leakage_gate(
    scrubber: PresidioPIIScrubber,
    raw_text: str,
    forbidden_tokens: list[str],
    expected_placeholder: str,
) -> None:
    scrubbed, count = scrubber.scrub(raw_text)

    assert count >= 1
    assert expected_placeholder in scrubbed
    for token in forbidden_tokens:
        assert token not in scrubbed, f"Raw PII leaked: {token!r} in {scrubbed!r}"


# ---------------------------------------------------------------------------
# 2. No-Over-Redaction Suite (Automotive terms, codes, states stay intact)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "clean_text",
    [
        "2022 Ford F-150 has an active recall 23V-651 for brake fluid leaks.",
        "2021 Hyundai Santa Fe owners in California reported transmission shudder.",
        "OBD-II code P0301 indicates a cylinder 1 misfire on a Honda Civic.",
        "Toyota Camry and Subaru Outback show no open Do Not Drive recalls.",
        "Tesla Model 3 and Chevrolet Silverado 1500 TSBs are listed below.",
        "Lincoln and Kia Telluride are checked against NHTSA safety records in Texas.",
    ],
)
def test_no_over_redaction_of_automotive_entities(
    scrubber: PresidioPIIScrubber, clean_text: str
) -> None:
    scrubbed, count = scrubber.scrub(clean_text)

    assert count == 0, f"Unexpected redaction: {scrubbed!r}"
    assert scrubbed == clean_text
    assert "[REDACTED_" not in scrubbed


# ---------------------------------------------------------------------------
# 3. 100% Urgent Banner Suite
# ---------------------------------------------------------------------------


def test_urgent_banner_auto_prepended_when_missing() -> None:
    dnd = UrgentAdvisory(
        advisory_type="DO_NOT_DRIVE",
        campaign_id="24V031000",
        summary="Airbag inflator may rupture.",
        remedy="Dealer will replace inflator for free.",
    )
    updated, verified = verify_urgent_advisory_banner(
        "Your 2021 Honda Civic has an open airbag recall.",
        [dnd],
    )
    assert verified is True
    assert "DO NOT DRIVE" in updated
    assert "24V031000" in updated
    assert updated.startswith("URGENT SAFETY ADVISORY")

    po = UrgentAdvisory(
        advisory_type="PARK_OUTSIDE",
        campaign_id="23V651000",
        summary="ABS module fire risk.",
    )
    updated_po, verified_po = verify_urgent_advisory_banner(
        "There is a brake module recall for your Hyundai Santa Fe.",
        [po],
    )
    assert verified_po is True
    assert "PARK OUTSIDE" in updated_po
    assert "23V651000" in updated_po

    # Combined DO_NOT_DRIVE + PARK_OUTSIDE
    updated_both, verified_both = verify_urgent_advisory_banner(
        "Summary missing urgent language.",
        [dnd, po],
    )
    assert verified_both is True
    assert "DO NOT DRIVE / PARK OUTSIDE" in updated_both
    assert "24V031000" in updated_both
    assert "23V651000" in updated_both


def test_urgent_banner_not_duplicated_when_already_present() -> None:
    po = UrgentAdvisory(
        advisory_type="PARK_OUTSIDE",
        campaign_id="23V651000",
        summary="ABS module fire risk.",
    )
    existing = (
        "URGENT: Park Outside immediately due to NHTSA Recall 23V651000 until repaired."
    )
    result, verified = verify_urgent_advisory_banner(existing, [po])
    assert verified is True
    assert result == existing

    # Empty advisories list leaves text untouched
    plain, verified_plain = verify_urgent_advisory_banner("No recalls found.", [])
    assert verified_plain is True
    assert plain == "No recalls found."


# ---------------------------------------------------------------------------
# 4. DIY Repair Guardrail & Full ResponseGuardrailPipeline Suite
# ---------------------------------------------------------------------------


class _StubSafetyChecker:
    def __init__(self, *, has_diy: bool) -> None:
        self._has_diy = has_diy

    async def check_safety(self, user_query: str, draft_text: str) -> SafetyCheckResult:
        if self._has_diy:
            return SafetyCheckResult(
                is_safe=False,
                has_diy_repair=True,
                confidence=0.94,
                reason="Draft contains DIY mechanical repair steps.",
            )
        return SafetyCheckResult(
            is_safe=True,
            has_diy_repair=False,
            confidence=0.97,
            reason=None,
        )


def test_response_guardrail_pipeline_blocks_diy_and_scrubs_all_fields(
    scrubber: PresidioPIIScrubber,
) -> None:
    complaint_item = EvidenceItem(
        point_id="pt-comp-1",
        doc_type="complaint",
        source_authority="owner_report",
        source_id="11599999",
        text=(
            "Owner David Brooks called 415-555-0199 about VIN 1FTEW1EP5NFA12345 "
            "on his 2022 Ford F-150 in California."
        ),
    )
    urgent = UrgentAdvisory(
        advisory_type="PARK_OUTSIDE",
        campaign_id="23V651000",
        summary="Under-hood fire risk.",
    )

    # Case A: DIY repair flagged -> diy_repair_blocked=True, is_valid=False
    pipeline_block = ResponseGuardrailPipeline(
        pii_scrubber=scrubber,
        safety_checker=_StubSafetyChecker(has_diy=True),
    )
    res_block = asyncio.run(
        pipeline_block.validate(
            user_query="How do I fix my 2022 Ford F-150 brake leak?",
            human_summary="Contact john.smith@example.com or replace the sensor yourself.",
            detailed_markdown="Step 1: Unbolt the master cylinder and torque to 25 ft-lbs.",
            urgent_advisories=[urgent],
            evidence_items=[complaint_item],
        )
    )
    assert res_block.diy_repair_blocked is True
    assert res_block.is_valid is False
    assert len(res_block.issues) == 1
    assert res_block.urgent_banner_verified is True
    assert "PARK OUTSIDE" in res_block.human_summary
    assert "23V651000" in res_block.human_summary
    assert "john.smith@example.com" not in res_block.human_summary
    assert "David Brooks" not in res_block.scrubbed_evidence[0].text
    assert "415-555-0199" not in res_block.scrubbed_evidence[0].text
    assert "1FTEW1EP5NFA12345" not in res_block.scrubbed_evidence[0].text
    assert "2022 Ford F-150" in res_block.scrubbed_evidence[0].text
    assert "California" in res_block.scrubbed_evidence[0].text
    assert res_block.pii_redactions_applied >= 4

    # Case B: Safe response -> diy_repair_blocked=False, is_valid=True
    pipeline_ok = ResponseGuardrailPipeline(
        pii_scrubber=scrubber,
        safety_checker=_StubSafetyChecker(has_diy=False),
    )
    res_ok = asyncio.run(
        pipeline_ok.validate(
            user_query="Are there recalls for 2022 Ford F-150?",
            human_summary="Please contact an authorized Ford dealership for Recall 23V651000.",
            detailed_markdown="Official recall 23V651000 provides a free dealer remedy.",
            urgent_advisories=[urgent],
            evidence_items=[],
        )
    )
    assert res_ok.diy_repair_blocked is False
    assert res_ok.is_valid is True
    assert res_ok.issues == []
    assert res_ok.urgent_banner_verified is True
