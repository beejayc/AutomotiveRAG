"""Safety guardrails: urgent advisory banner verifier and ResponseGuardrailPipeline."""

from __future__ import annotations

from pydantic import BaseModel, Field

from rag.guardrails.pii_scrubber import PresidioPIIScrubber
from rag.llm.protocols import SafetyDecisionChecker
from rag.schemas import EvidenceItem, UrgentAdvisory


def _build_urgent_banner(advisories: list[UrgentAdvisory]) -> str:
    has_dnd = any(a.advisory_type == "DO_NOT_DRIVE" for a in advisories)
    has_po = any(a.advisory_type == "PARK_OUTSIDE" for a in advisories)

    if has_dnd and has_po:
        heading = "URGENT SAFETY ADVISORY — DO NOT DRIVE / PARK OUTSIDE"
        action = (
            "Do not drive this vehicle and park it outdoors away from structures "
            "until an authorized dealer completes the free recall repair."
        )
    elif has_dnd:
        heading = "URGENT SAFETY ADVISORY — DO NOT DRIVE"
        action = (
            "Do not drive this vehicle. Contact an authorized dealership or towing "
            "service immediately for the free recall remedy."
        )
    else:
        heading = "URGENT SAFETY ADVISORY — PARK OUTSIDE"
        action = (
            "Park this vehicle outdoors and away from structures until an authorized "
            "dealer completes the free recall remedy."
        )

    campaigns = ", ".join(dict.fromkeys(a.campaign_id for a in advisories if a.campaign_id))
    campaign_note = f" (NHTSA Recall {campaigns})" if campaigns else ""
    return f"{heading}{campaign_note}: {action}"


def verify_urgent_advisory_banner(
    human_summary: str,
    urgent_advisories: list[UrgentAdvisory],
) -> tuple[str, bool]:
    """Ensure every ``DO_NOT_DRIVE`` / ``PARK_OUTSIDE`` recall appears in ``human_summary``.

    If any urgent advisory wording or campaign ID is missing from ``human_summary``,
    deterministically prepends a canonical safety banner.

    Returns ``(verified_summary, banner_verified)`` where ``banner_verified`` is
    ``True`` once the urgent warning is guaranteed present (or none is required).
    """
    if not urgent_advisories:
        return human_summary, True

    lowered = human_summary.lower()
    needs_banner = False

    for adv in urgent_advisories:
        required_phrase = (
            "do not drive" if adv.advisory_type == "DO_NOT_DRIVE" else "park outside"
        )
        if required_phrase not in lowered:
            needs_banner = True
            break
        if adv.campaign_id and adv.campaign_id.lower() not in lowered:
            needs_banner = True
            break

    if not needs_banner:
        return human_summary, True

    banner = _build_urgent_banner(urgent_advisories)
    updated = f"{banner}\n\n{human_summary.strip()}" if human_summary.strip() else banner
    return updated, True


class GuardrailValidationResult(BaseModel):
    """Output of :class:`ResponseGuardrailPipeline`."""

    human_summary: str
    detailed_markdown: str
    scrubbed_evidence: list[EvidenceItem] = Field(default_factory=list)
    pii_redactions_applied: int = Field(default=0, ge=0)
    urgent_banner_verified: bool = True
    diy_repair_blocked: bool = False
    is_valid: bool = True
    issues: list[str] = Field(default_factory=list)


class ResponseGuardrailPipeline:
    """Combines Presidio PII scrubbing, urgent banner verification, and DIY check."""

    def __init__(
        self,
        *,
        pii_scrubber: PresidioPIIScrubber,
        safety_checker: SafetyDecisionChecker | None = None,
    ) -> None:
        self.pii_scrubber = pii_scrubber
        self.safety_checker = safety_checker

    async def validate(
        self,
        *,
        user_query: str,
        human_summary: str,
        detailed_markdown: str,
        urgent_advisories: list[UrgentAdvisory] | None = None,
        evidence_items: list[EvidenceItem] | None = None,
    ) -> GuardrailValidationResult:
        """Run all three outbound safety & privacy guardrails in deterministic order."""
        advisories = list(urgent_advisories or [])
        items = list(evidence_items or [])

        # 1. Local Microsoft Presidio PII scrubbing
        scrubbed_summary, summary_redactions = self.pii_scrubber.scrub(human_summary)
        scrubbed_markdown, md_redactions = self.pii_scrubber.scrub(detailed_markdown)
        total_redactions = summary_redactions + md_redactions

        scrubbed_evidence: list[EvidenceItem] = []
        for item in items:
            if item.source_authority == "owner_report":
                clean_text, count = self.pii_scrubber.scrub(item.text)
                total_redactions += count
                if count > 0:
                    scrubbed_evidence.append(item.model_copy(update={"text": clean_text}))
                else:
                    scrubbed_evidence.append(item)
            else:
                scrubbed_evidence.append(item)

        # 2. Deterministic urgent advisory banner verification
        verified_summary, banner_ok = verify_urgent_advisory_banner(
            scrubbed_summary, advisories
        )

        # 3. DIY mechanical repair / unsafe advice guardrail
        issues: list[str] = []
        diy_blocked = False
        if self.safety_checker is not None:
            combined_draft = f"{verified_summary}\n\n{scrubbed_markdown}".strip()
            safety_res = await self.safety_checker.check_safety(
                user_query, combined_draft
            )
            if not safety_res.is_safe or safety_res.has_diy_repair:
                diy_blocked = True
                issues.append(
                    safety_res.reason
                    or "Draft contained prohibited DIY mechanical repair instructions."
                )

        return GuardrailValidationResult(
            human_summary=verified_summary,
            detailed_markdown=scrubbed_markdown,
            scrubbed_evidence=scrubbed_evidence,
            pii_redactions_applied=total_redactions,
            urgent_banner_verified=banner_ok,
            diy_repair_blocked=diy_blocked,
            is_valid=(banner_ok and not diy_blocked),
            issues=issues,
        )
