"""Neo4j-backed Side-by-Side Used-Car Safety Comparison & Report Generator.

Queries Neo4j ``Vehicle``, ``HAS_DEFECT_STATS``, ``Recall``, ``Investigation``,
``TSB``, and ``SHARES_POWERTRAIN_WITH`` relationships using parameterized
read-only Cypher to produce a deterministic Safety Scorecard and an exportable
Markdown report.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from rag.schemas import (
    CompareVehicleInput,
    ComparisonHighlight,
    ComponentDefectStat,
    RiskTier,
    SharedPowertrainRisk,
    UrgentAdvisory,
    VehicleCatalogResponse,
    VehicleCompareResponse,
    VehicleInvestigationSummary,
    VehicleOption,
    VehicleRecallSummary,
    VehicleSafetyProfile,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Parameterized Read-Only Cypher Queries
# ---------------------------------------------------------------------------

_CYPHER_LIST_VEHICLES = """
MATCH (v:Vehicle)
WHERE ($make = '' OR v.make = $make)
  AND ($year = 0 OR v.year = $year)
  AND ($q = '' OR toUpper(v.vehicle_key) CONTAINS $q)
RETURN v.vehicle_key AS vehicle_key,
       v.make AS make,
       v.model AS model,
       v.year AS year,
       coalesce(v.fuel_types, []) AS fuel_types,
       coalesce(v.is_ev_available, false) AS is_ev_available
ORDER BY v.year DESC, v.make ASC, v.model ASC
LIMIT $limit
""".strip()

_CYPHER_VEHICLE_META = """
MATCH (v:Vehicle {vehicle_key: $vehicle_key})
RETURN v.vehicle_key AS vehicle_key,
       v.make AS make,
       v.model AS model,
       v.year AS year,
       coalesce(v.fuel_types, []) AS fuel_types,
       coalesce(v.drive_types, []) AS drive_types,
       coalesce(v.vclasses, []) AS vclasses,
       v.mpg_comb_min AS mpg_comb_min,
       v.mpg_comb_max AS mpg_comb_max,
       coalesce(v.is_ev_available, false) AS is_ev_available
LIMIT 1
""".strip()

_CYPHER_VEHICLE_DEFECT_STATS = """
MATCH (v:Vehicle {vehicle_key: $vehicle_key})-[s:HAS_DEFECT_STATS]->(c:Component)
RETURN c.component_id AS component_id,
       c.name_canonical AS component_name,
       coalesce(c.l1_category, '') AS l1_category,
       coalesce(s.complaint_count, 0) AS complaint_count,
       coalesce(s.crash_count, 0) AS crash_count,
       coalesce(s.fire_count, 0) AS fire_count,
       coalesce(s.injury_count, 0) AS injury_count,
       coalesce(s.death_count, 0) AS death_count,
       coalesce(s.towed_count, 0) AS towed_count,
       coalesce(s.medical_attn_count, 0) AS medical_attn_count,
       s.avg_mileage_valid AS avg_mileage_valid,
       s.latest_complaint_date AS latest_complaint_date
ORDER BY s.death_count DESC,
         s.fire_count DESC,
         s.crash_count DESC,
         s.complaint_count DESC
""".strip()

_CYPHER_VEHICLE_RECALLS = """
MATCH (r:Recall)-[:AFFECTS]->(v:Vehicle {vehicle_key: $vehicle_key})
OPTIONAL MATCH (r)-[:TARGETS_COMPONENT]->(c:Component)
RETURN r.campaign_id AS campaign_id,
       coalesce(r.subject, '') AS subject,
       coalesce(r.defect_summary, '') AS defect_summary,
       coalesce(r.consequence, '') AS consequence,
       coalesce(r.remedy, '') AS remedy,
       r.report_date AS report_date,
       r.units_affected AS units_affected,
       coalesce(r.do_not_drive, false) AS do_not_drive,
       coalesce(r.park_outside, false) AS park_outside,
       r.recall_link AS recall_link,
       collect(DISTINCT c.name_canonical)[0..4] AS components
ORDER BY coalesce(r.do_not_drive, false) DESC,
         coalesce(r.park_outside, false) DESC,
         r.report_date DESC,
         r.campaign_id DESC
""".strip()

_CYPHER_VEHICLE_INVESTIGATIONS = """
MATCH (inv:Investigation)-[:INVESTIGATES]->(v:Vehicle {vehicle_key: $vehicle_key})
RETURN inv.action_number AS action_number,
       coalesce(inv.inv_type, '') AS inv_type,
       coalesce(inv.status, '') AS status,
       inv.open_date AS open_date,
       inv.close_date AS close_date,
       coalesce(inv.subject, '') AS subject
ORDER BY CASE WHEN toUpper(status) = 'OPEN' THEN 0 ELSE 1 END,
         open_date DESC,
         action_number DESC
""".strip()

_CYPHER_VEHICLE_TSB_COUNT = """
MATCH (t:TSB)-[:APPLIES_TO]->(v:Vehicle {vehicle_key: $vehicle_key})
RETURN count(DISTINCT t) AS tsb_count
""".strip()

_CYPHER_VEHICLE_SHARED_POWERTRAIN = """
MATCH (v:Vehicle {vehicle_key: $vehicle_key})-[sp:SHARES_POWERTRAIN_WITH]-(peer:Vehicle)
OPTIONAL MATCH (r:Recall)-[:AFFECTS]->(peer)
OPTIONAL MATCH (inv:Investigation)-[:INVESTIGATES]->(peer)
WITH peer.vehicle_key AS peer_vehicle_key,
     coalesce(sp.shared_signature, '') AS shared_signature,
     coalesce(sp.powertrain_kind, 'powertrain') AS powertrain_kind,
     collect(DISTINCT r) AS peer_recalls,
     collect(DISTINCT inv) AS peer_invs
RETURN peer_vehicle_key,
       shared_signature,
       powertrain_kind,
       size(peer_recalls) AS peer_recall_count,
       size([x IN peer_recalls WHERE coalesce(x.do_not_drive, false) OR coalesce(x.park_outside, false)]) AS peer_urgent_count,
       size(peer_invs) AS peer_investigation_count,
       [x IN peer_recalls | x.campaign_id][0..3] AS sample_campaigns
ORDER BY peer_urgent_count DESC, peer_recall_count DESC, peer_investigation_count DESC
LIMIT 12
""".strip()

COMPARISON_DISCLAIMERS: list[str] = [
    (
        "Knowledge Graph Safety Scores (0–100) are deterministic indicators derived from "
        "NHTSA Recalls, ODI Investigations, Manufacturer TSBs, Shared-Powertrain sibling records, "
        "and unverified consumer complaints. Official NHTSA 5-Star NCAP Crash Test Ratings "
        "(frontal, side, rollover) are sourced separately from api.nhtsa.gov/SafetyRatings."
    ),
    (
        "Owner complaint defect statistics (HAS_DEFECT_STATS) reflect unverified consumer "
        "reports submitted to NHTSA and are not official defect determinations."
    ),
    (
        "Always verify open recalls for a specific used vehicle by running its 17-character "
        "VIN at https://www.nhtsa.gov/recalls and scheduling a pre-purchase inspection."
    ),
]


# ---------------------------------------------------------------------------
# Deterministic Scoring & Formatting Helpers
# ---------------------------------------------------------------------------


def format_vehicle_label(year: int, make: str, model: str) -> str:
    """Format a human-readable vehicle display label (e.g. ``2022 Honda Civic``)."""
    return f"{year} {make.title()} {model.title()}"


def compute_safety_score(
    *,
    do_not_drive_count: int,
    park_outside_count: int,
    recall_count: int,
    open_investigation_count: int,
    closed_investigation_count: int,
    total_complaints: int,
    total_crashes: int,
    total_fires: int,
    total_deaths: int,
    peer_urgent_count: int,
    peer_recall_count: int,
) -> tuple[int, RiskTier]:
    """Compute a transparent 0–100 safety score and risk tier.

    Higher scores indicate lower observed safety-defect exposure in the Knowledge Graph.
    """
    deductions = 0.0
    deductions += min(40.0, do_not_drive_count * 25.0)
    deductions += min(30.0, park_outside_count * 18.0)
    deductions += min(24.0, recall_count * 4.0)
    deductions += min(16.0, open_investigation_count * 8.0 + closed_investigation_count * 2.0)

    # Unverified owner complaint severity (bounded at 15 points so official records dominate)
    complaint_penalty = (
        total_deaths * 5.0
        + total_fires * 2.0
        + total_crashes * 0.5
        + total_complaints * 0.02
    )
    deductions += min(15.0, complaint_penalty)

    # Shared-powertrain sibling exposure (bounded at 10 points)
    powertrain_penalty = peer_urgent_count * 4.0 + peer_recall_count * 0.5
    deductions += min(10.0, powertrain_penalty)

    score = max(0, min(100, round(100.0 - deductions)))

    if score >= 80:
        tier: RiskTier = "Low"
    elif score >= 60:
        tier = "Moderate"
    elif score >= 40:
        tier = "Elevated"
    else:
        tier = "High"
    return score, tier


def build_comparison_highlights(
    profiles: list[VehicleSafetyProfile],
) -> list[ComparisonHighlight]:
    """Generate structured category-by-category winner callouts."""
    if len(profiles) < 2:
        return []

    found = [p for p in profiles if p.found_in_graph]
    if len(found) < 2:
        return []

    highlights: list[ComparisonHighlight] = []

    def _label(p: VehicleSafetyProfile) -> str:
        return format_vehicle_label(p.year, p.make, p.model)

    # 1. Urgent Advisories
    min_urgent = min(p.urgent_advisory_count for p in found)
    urgent_winners = [p for p in found if p.urgent_advisory_count == min_urgent]
    if len(urgent_winners) == 1:
        w = urgent_winners[0]
        highlights.append(
            ComparisonHighlight(
                category="Urgent Advisories",
                winner_vehicle_key=w.vehicle_key,
                summary=f"{_label(w)} has fewer Do Not Drive / Park Outside advisories ({w.urgent_advisory_count}).",
            )
        )
    else:
        highlights.append(
            ComparisonHighlight(
                category="Urgent Advisories",
                winner_vehicle_key=None,
                summary=(
                    "Neither vehicle has active Do Not Drive or Park Outside advisories."
                    if min_urgent == 0
                    else f"Tied at {min_urgent} urgent advisory(s) each."
                ),
            )
        )

    # 2. Official Recalls
    min_recalls = min(p.recall_count for p in found)
    recall_winners = [p for p in found if p.recall_count == min_recalls]
    if len(recall_winners) == 1:
        w = recall_winners[0]
        highlights.append(
            ComparisonHighlight(
                category="Official Recalls",
                winner_vehicle_key=w.vehicle_key,
                summary=f"{_label(w)} has fewer NHTSA safety recalls ({w.recall_count}).",
            )
        )
    else:
        highlights.append(
            ComparisonHighlight(
                category="Official Recalls",
                winner_vehicle_key=None,
                summary=f"Tied at {min_recalls} NHTSA recall(s) each.",
            )
        )

    # 3. ODI Investigations
    min_inv = min((p.open_investigation_count, p.investigation_count) for p in found)
    inv_winners = [
        p
        for p in found
        if (p.open_investigation_count, p.investigation_count) == min_inv
    ]
    if len(inv_winners) == 1:
        w = inv_winners[0]
        highlights.append(
            ComparisonHighlight(
                category="NHTSA Investigations",
                winner_vehicle_key=w.vehicle_key,
                summary=(
                    f"{_label(w)} has fewer ODI investigations "
                    f"({w.investigation_count} total, {w.open_investigation_count} open)."
                ),
            )
        )
    else:
        highlights.append(
            ComparisonHighlight(
                category="NHTSA Investigations",
                winner_vehicle_key=None,
                summary=f"Tied at {min_inv[1]} total investigation(s) ({min_inv[0]} open).",
            )
        )

    # 4. Owner Complaint Severity (Unverified)
    min_cmpl = min(
        (p.total_deaths, p.total_fires, p.total_crashes, p.total_complaints)
        for p in found
    )
    cmpl_winners = [
        p
        for p in found
        if (p.total_deaths, p.total_fires, p.total_crashes, p.total_complaints) == min_cmpl
    ]
    if len(cmpl_winners) == 1:
        w = cmpl_winners[0]
        highlights.append(
            ComparisonHighlight(
                category="Owner Complaint Volume (Unverified)",
                winner_vehicle_key=w.vehicle_key,
                summary=(
                    f"{_label(w)} has lower owner-reported complaint severity "
                    f"({w.total_complaints:,} complaints, {w.total_crashes} crashes, {w.total_fires} fires)."
                ),
            )
        )
    else:
        highlights.append(
            ComparisonHighlight(
                category="Owner Complaint Volume (Unverified)",
                winner_vehicle_key=None,
                summary="Similar unverified owner complaint profiles across compared vehicles.",
            )
        )

    # 5. Shared-Powertrain Sibling Risk
    min_pt = min(p.shared_powertrain_recall_count for p in found)
    pt_winners = [p for p in found if p.shared_powertrain_recall_count == min_pt]
    if len(pt_winners) == 1:
        w = pt_winners[0]
        highlights.append(
            ComparisonHighlight(
                category="Shared-Powertrain Risk",
                winner_vehicle_key=w.vehicle_key,
                summary=(
                    f"{_label(w)} has lower sibling-powertrain recall exposure "
                    f"({w.shared_powertrain_recall_count} sibling recalls across {w.shared_powertrain_peer_count} peers)."
                ),
            )
        )
    else:
        highlights.append(
            ComparisonHighlight(
                category="Shared-Powertrain Risk",
                winner_vehicle_key=None,
                summary=f"Tied at {min_pt} shared-powertrain sibling recall(s).",
            )
        )

    # 6. Official NHTSA 5-Star Crashworthiness (NCAP)
    ncap_rated = [
        p for p in found if p.ncap_rating is not None and p.ncap_rating.overall_rating is not None
    ]
    if len(ncap_rated) >= 2:
        max_stars = max(p.ncap_rating.overall_rating or 0 for p in ncap_rated)
        star_winners = [
            p for p in ncap_rated if (p.ncap_rating.overall_rating or 0) == max_stars
        ]
        if len(star_winners) == 1:
            w = star_winners[0]
            highlights.append(
                ComparisonHighlight(
                    category="NHTSA 5-Star Crashworthiness (NCAP)",
                    winner_vehicle_key=w.vehicle_key,
                    summary=f"{_label(w)} achieves a higher official NHTSA Overall Crash Rating ({max_stars}/5 Stars).",
                )
            )
        else:
            highlights.append(
                ComparisonHighlight(
                    category="NHTSA 5-Star Crashworthiness (NCAP)",
                    winner_vehicle_key=None,
                    summary=f"Both vehicles earned {max_stars}/5 Stars overall in NHTSA NCAP crash testing.",
                )
            )

    return highlights


def build_verdict(
    profiles: list[VehicleSafetyProfile],
) -> tuple[str | None, str]:
    """Return ``(recommended_vehicle_key, plain_language_verdict)``."""
    found = [p for p in profiles if p.found_in_graph]
    if not found:
        return (
            None,
            "None of the selected vehicles were found in the Knowledge Graph (2018–2026 PoC scope). "
            "Verify the make, model, and year or choose from the vehicle catalog.",
        )

    if len(profiles) == 1:
        p = found[0]
        label = format_vehicle_label(p.year, p.make, p.model)
        return (
            p.vehicle_key,
            f"{label} achieves a Knowledge Graph Safety Score of {p.safety_score}/100 "
            f"({p.risk_tier} Risk) with {p.recall_count} NHTSA recall(s), "
            f"{p.urgent_advisory_count} urgent advisory(s), {p.investigation_count} ODI "
            f"investigation(s), and {p.total_complaints:,} unverified owner complaint(s).",
        )

    if len(found) < len(profiles):
        missing = [
            format_vehicle_label(p.year, p.make, p.model)
            for p in profiles
            if not p.found_in_graph
        ]
        present = found[0]
        return (
            present.vehicle_key,
            f"Only {format_vehicle_label(present.year, present.make, present.model)} "
            f"(Safety Score {present.safety_score}/100, {present.risk_tier} Risk) was found in the "
            f"Knowledge Graph; no records were found for {', '.join(missing)}.",
        )

    ranked = sorted(
        found,
        key=lambda p: (
            p.safety_score,
            -p.urgent_advisory_count,
            -p.recall_count,
            -p.total_complaints,
        ),
        reverse=True,
    )
    top = ranked[0]
    runner_up = ranked[1]

    top_label = format_vehicle_label(top.year, top.make, top.model)
    runner_label = format_vehicle_label(runner_up.year, runner_up.make, runner_up.model)

    if (
        top.safety_score == runner_up.safety_score
        and top.recall_count == runner_up.recall_count
        and top.urgent_advisory_count == runner_up.urgent_advisory_count
    ):
        return (
            None,
            f"{top_label} and {runner_label} are closely matched on safety "
            f"(both scoring {top.safety_score}/100, {top.risk_tier} Risk). "
            "Review specific recall remedies and verify the exact VIN before purchasing.",
        )

    return (
        top.vehicle_key,
        f"{top_label} edges out {runner_label} on overall Knowledge Graph safety profile "
        f"({top.safety_score}/100 [{top.risk_tier} Risk] vs. {runner_up.safety_score}/100 "
        f"[{runner_up.risk_tier} Risk]), with {top.recall_count} vs. {runner_up.recall_count} "
        f"NHTSA recalls and {top.urgent_advisory_count} vs. {runner_up.urgent_advisory_count} "
        "urgent advisories.",
    )


def render_comparison_markdown(response: VehicleCompareResponse) -> str:
    """Render a publication-ready Markdown Safety Score or Side-by-Side Comparison Report."""
    labels = [
        format_vehicle_label(v.year, v.make, v.model) for v in response.vehicles
    ]
    is_single = len(response.vehicles) == 1
    title = labels[0] if is_single else " vs. ".join(labels)
    report_heading = (
        f"# Car Safety Score Report: {title}"
        if is_single
        else f"# Side by Side Car Safety Comparison: {title}"
    )
    scorecard_heading = (
        "## Safety Scorecard" if is_single else "## Side-by-Side Safety Scorecard"
    )

    lines: list[str] = [
        report_heading,
        "",
        f"- **Generated:** {response.compared_at}",
        f"- **NHTSA Data As Of:** {response.data_as_of}",
        "- **Source:** AutoSafety Intelligence Knowledge Graph (Neo4j)",
        "",
        "## Executive Verdict",
        "",
        response.verdict_summary,
        "",
        scorecard_heading,
        "",
    ]

    # Scorecard table header
    header_cols = ["Metric"] + labels
    lines.append("| " + " | ".join(header_cols) + " |")
    lines.append("| " + " | ".join(["---"] * len(header_cols)) + " |")

    def _row(metric: str, values: list[str]) -> str:
        return "| " + " | ".join([metric] + values) + " |"

    def _fmt_stars(val: int | None) -> str:
        return f"{val}/5 Stars" if val is not None else "Not Rated"

    vs = response.vehicles
    lines.append(_row("Graph Coverage", ["Found" if v.found_in_graph else "Not Found" for v in vs]))
    lines.append(_row("NHTSA 5-Star Overall (NCAP)", [
        f"**{_fmt_stars(v.ncap_rating.overall_rating)}**" if v.ncap_rating else "Not Rated"
        for v in vs
    ]))
    lines.append(_row("NCAP Frontal / Side / Rollover", [
        (
            f"{_fmt_stars(v.ncap_rating.front_crash_rating)} · "
            f"{_fmt_stars(v.ncap_rating.side_crash_rating)} · "
            f"{_fmt_stars(v.ncap_rating.rollover_rating)}"
        )
        if v.ncap_rating
        else "Not Rated"
        for v in vs
    ]))
    lines.append(_row("Safety Score (0–100)", [f"**{v.safety_score}/100**" for v in vs]))
    lines.append(_row("Risk Tier", [v.risk_tier for v in vs]))
    lines.append(_row("Official NHTSA Recalls", [str(v.recall_count) for v in vs]))
    lines.append(_row("Urgent Advisories (DND / Park Outside)", [
        f"{v.urgent_advisory_count} ({v.do_not_drive_count} DND / {v.park_outside_count} PO)"
        for v in vs
    ]))
    lines.append(_row("ODI Investigations (Open / Total)", [
        f"{v.open_investigation_count} open / {v.investigation_count} total" for v in vs
    ]))
    lines.append(_row("Manufacturer TSBs", [str(v.tsb_count) for v in vs]))
    lines.append(_row("Owner Complaints *(Unverified)*", [f"{v.total_complaints:,}" for v in vs]))
    lines.append(_row("Reported Crashes *(Unverified)*", [f"{v.total_crashes:,}" for v in vs]))
    lines.append(_row("Reported Fires *(Unverified)*", [f"{v.total_fires:,}" for v in vs]))
    lines.append(_row("Reported Injuries / Deaths *(Unverified)*", [
        f"{v.total_injuries:,} / {v.total_deaths:,}" for v in vs
    ]))
    lines.append(_row("Shared-Powertrain Peers", [str(v.shared_powertrain_peer_count) for v in vs]))
    lines.append(_row("Shared-Powertrain Sibling Recalls", [str(v.shared_powertrain_recall_count) for v in vs]))
    lines.append("")

    if response.highlights:
        lines.append("## Category Highlights")
        lines.append("")
        for h in response.highlights:
            lines.append(f"- **{h.category}:** {h.summary}")
        lines.append("")

    # Per-vehicle breakdown
    for v in vs:
        vlabel = format_vehicle_label(v.year, v.make, v.model)
        lines.append(f"## {vlabel} (`{v.vehicle_key}`)")
        lines.append("")

        if not v.found_in_graph:
            lines.append("_No Knowledge Graph records found for this vehicle._")
            lines.append("")
            continue

        # Official NHTSA 5-Star NCAP Crashworthiness
        if v.ncap_rating is not None:
            ncap = v.ncap_rating
            lines.append("### Official NHTSA 5-Star Crashworthiness (NCAP)")
            lines.append("")
            if ncap.vehicle_description:
                lines.append(f"- **Tested Configuration:** {ncap.vehicle_description}")
            lines.append(
                f"- **Overall:** {_fmt_stars(ncap.overall_rating)} · "
                f"**Frontal:** {_fmt_stars(ncap.front_crash_rating)} · "
                f"**Side:** {_fmt_stars(ncap.side_crash_rating)} · "
                f"**Rollover:** {_fmt_stars(ncap.rollover_rating)}"
                + (
                    f" ({ncap.rollover_possibility_pct:.1f}% rollover risk)"
                    if ncap.rollover_possibility_pct is not None
                    else ""
                )
            )
            tech_parts = [
                f"ESC: {ncap.electronic_stability_control}" if ncap.electronic_stability_control else "",
                f"FCW: {ncap.forward_collision_warning}" if ncap.forward_collision_warning else "",
                f"LDW: {ncap.lane_departure_warning}" if ncap.lane_departure_warning else "",
            ]
            tech_str = " · ".join(p for p in tech_parts if p)
            if tech_str:
                lines.append(f"- **Crash Avoidance Tech:** {tech_str}")
            if ncap.nhtsa_url:
                lines.append(f"- **Official NHTSA Page:** {ncap.nhtsa_url}")
            lines.append("")

        # Urgent advisories
        if v.urgent_advisories:
            lines.append("### Urgent Safety Advisories")
            lines.append("")
            for adv in v.urgent_advisories:
                tag = "DO NOT DRIVE" if adv.advisory_type == "DO_NOT_DRIVE" else "PARK OUTSIDE"
                link = f" ([NHTSA Notice]({adv.source_url}))" if adv.source_url else ""
                lines.append(f"- **[{tag}] Campaign {adv.campaign_id}**{link}: {adv.summary}")
                if adv.remedy:
                    lines.append(f"  - *Remedy:* {adv.remedy}")
            lines.append("")

        # Recalls
        lines.append(f"### Official NHTSA Recalls ({v.recall_count})")
        lines.append("")
        if v.recalls:
            for r in v.recalls[:15]:
                flags: list[str] = []
                if r.do_not_drive:
                    flags.append("DO NOT DRIVE")
                if r.park_outside:
                    flags.append("PARK OUTSIDE")
                flag_str = f" **[{' / '.join(flags)}]**" if flags else ""
                date_str = f" ({r.report_date})" if r.report_date else ""
                link_str = f" — [NHTSA Link]({r.recall_link})" if r.recall_link else ""
                lines.append(
                    f"- **{r.campaign_id}**{date_str}{flag_str}: {r.subject or r.defect_summary or 'Recall details'}{link_str}"
                )
        else:
            lines.append("- No official NHTSA recalls recorded in the Knowledge Graph.")
        lines.append("")

        # Investigations
        lines.append(f"### NHTSA ODI Investigations ({v.investigation_count})")
        lines.append("")
        if v.investigations:
            for inv in v.investigations[:10]:
                lines.append(
                    f"- **{inv.action_number}** ({inv.inv_type or 'ODI'}, {inv.status or 'UNKNOWN'}, opened {inv.open_date or 'N/A'}): {inv.subject or 'N/A'}"
                )
        else:
            lines.append("- No ODI investigations recorded.")
        lines.append("")

        # Top Defect Components
        lines.append("### Top Owner-Reported Defect Components *(Unverified Owner Reports)*")
        lines.append("")
        if v.top_defect_components:
            lines.append("| Component | Complaints | Crashes | Fires | Injuries | Deaths | Avg Mileage |")
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
            for comp in v.top_defect_components[:8]:
                miles = f"{comp.avg_mileage_valid:,.0f} mi" if comp.avg_mileage_valid else "N/A"
                lines.append(
                    f"| {comp.component_name} | {comp.complaint_count:,} | {comp.crash_count:,} | "
                    f"{comp.fire_count:,} | {comp.injury_count:,} | {comp.death_count:,} | {miles} |"
                )
        else:
            lines.append("- No `HAS_DEFECT_STATS` owner complaint aggregates recorded.")
        lines.append("")

        # Shared-Powertrain Risks
        lines.append("### Shared-Powertrain Sibling Risks")
        lines.append("")
        if v.shared_powertrain_risks:
            for pt in v.shared_powertrain_risks[:8]:
                camps = f" (e.g. {', '.join(pt.sample_campaigns)})" if pt.sample_campaigns else ""
                lines.append(
                    f"- **{pt.peer_vehicle_key}** (`{pt.shared_signature}`, {pt.powertrain_kind}): "
                    f"{pt.peer_recall_count} recalls ({pt.peer_urgent_count} urgent), "
                    f"{pt.peer_investigation_count} investigations{camps}"
                )
        else:
            lines.append("- No shared-powertrain sibling vehicles recorded.")
        lines.append("")

    # Disclaimers
    lines.append("## Disclaimers")
    lines.append("")
    for d in response.disclaimers:
        lines.append(f"- {d}")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Async Neo4j VehicleSafetyComparer Service
# ---------------------------------------------------------------------------


class VehicleSafetyComparer:
    """Queries Neo4j to compare 2–3 vehicles side-by-side and generate reports."""

    def __init__(
        self,
        driver: Any,
        *,
        database: str = "neo4j",
        timeout_seconds: float = 8.0,
        data_as_of: str = "2026-12-05",
        ncap_client: Any | None = None,
    ) -> None:
        self._driver = driver
        self._database = database
        self._timeout_seconds = timeout_seconds
        self._data_as_of = data_as_of
        self._ncap_client = ncap_client

    async def _execute_read(
        self, cypher: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        query_params = params or {}

        async def _tx_fn(tx: Any) -> list[dict[str, Any]]:
            result = await tx.run(cypher, **query_params)
            if hasattr(result, "data"):
                return await result.data()
            rows: list[dict[str, Any]] = []
            async for rec in result:
                rows.append(dict(rec))
            return rows

        async def _run() -> list[dict[str, Any]]:
            async with self._driver.session(database=self._database) as session:
                return await session.execute_read(_tx_fn)

        return await asyncio.wait_for(_run(), timeout=self._timeout_seconds)

    async def list_vehicles(
        self,
        *,
        make: str = "",
        year: int = 0,
        query: str = "",
        limit: int = 500,
    ) -> VehicleCatalogResponse:
        """List selectable vehicles from Neo4j."""
        rows = await self._execute_read(
            _CYPHER_LIST_VEHICLES,
            {
                "make": make.strip().upper(),
                "year": int(year or 0),
                "q": query.strip().upper(),
                "limit": max(1, min(limit, 2000)),
            },
        )
        options = [
            VehicleOption(
                vehicle_key=str(r["vehicle_key"]),
                make=str(r["make"]),
                model=str(r["model"]),
                year=int(r["year"]),
                fuel_types=[str(f) for f in (r.get("fuel_types") or []) if f],
                is_ev_available=bool(r.get("is_ev_available")),
            )
            for r in rows
            if r.get("vehicle_key")
        ]
        return VehicleCatalogResponse(vehicles=options, total=len(options))

    async def fetch_vehicle_profile(
        self, vehicle_input: CompareVehicleInput
    ) -> VehicleSafetyProfile:
        """Fetch full Knowledge Graph safety profile for a single vehicle."""
        vk = vehicle_input.vehicle_key
        make = vehicle_input.make.strip().upper()
        model = vehicle_input.model.strip().upper()
        year = vehicle_input.year

        async def _fetch_ncap() -> Any:
            if self._ncap_client is None:
                return None
            return await self._ncap_client.get_rating(year=year, make=make, model=model)

        meta_rows, defect_rows, recall_rows, inv_rows, tsb_rows, pt_rows, ncap_rating = (
            await asyncio.gather(
                self._execute_read(_CYPHER_VEHICLE_META, {"vehicle_key": vk}),
                self._execute_read(_CYPHER_VEHICLE_DEFECT_STATS, {"vehicle_key": vk}),
                self._execute_read(_CYPHER_VEHICLE_RECALLS, {"vehicle_key": vk}),
                self._execute_read(_CYPHER_VEHICLE_INVESTIGATIONS, {"vehicle_key": vk}),
                self._execute_read(_CYPHER_VEHICLE_TSB_COUNT, {"vehicle_key": vk}),
                self._execute_read(_CYPHER_VEHICLE_SHARED_POWERTRAIN, {"vehicle_key": vk}),
                _fetch_ncap(),
            )
        )

        if not meta_rows:
            return VehicleSafetyProfile(
                vehicle_key=vk,
                make=make,
                model=model,
                year=year,
                found_in_graph=False,
                safety_score=0,
                risk_tier="Moderate",
                ncap_rating=ncap_rating,
            )

        meta = meta_rows[0]

        # Defect stats aggregation across all components + top 10 list
        all_defects: list[ComponentDefectStat] = []
        total_complaints = 0
        total_crashes = 0
        total_fires = 0
        total_injuries = 0
        total_deaths = 0
        for r in defect_rows:
            cc = int(r.get("complaint_count") or 0)
            cr = int(r.get("crash_count") or 0)
            fi = int(r.get("fire_count") or 0)
            inj = int(r.get("injury_count") or 0)
            de = int(r.get("death_count") or 0)
            total_complaints += cc
            total_crashes += cr
            total_fires += fi
            total_injuries += inj
            total_deaths += de
            all_defects.append(
                ComponentDefectStat(
                    component_id=str(r.get("component_id") or ""),
                    component_name=str(r.get("component_name") or r.get("component_id") or "Unknown"),
                    l1_category=str(r.get("l1_category") or ""),
                    complaint_count=cc,
                    crash_count=cr,
                    fire_count=fi,
                    injury_count=inj,
                    death_count=de,
                    towed_count=int(r.get("towed_count") or 0),
                    medical_attn_count=int(r.get("medical_attn_count") or 0),
                    avg_mileage_valid=(
                        float(r["avg_mileage_valid"])
                        if isinstance(r.get("avg_mileage_valid"), (int, float))
                        else None
                    ),
                    latest_complaint_date=(
                        int(r["latest_complaint_date"])
                        if isinstance(r.get("latest_complaint_date"), int)
                        else None
                    ),
                )
            )

        # Recalls & deterministic urgent advisories
        recalls: list[VehicleRecallSummary] = []
        urgent_advisories: list[UrgentAdvisory] = []
        do_not_drive_count = 0
        park_outside_count = 0
        for r in recall_rows:
            cid = str(r.get("campaign_id") or "")
            if not cid:
                continue
            dnd = bool(r.get("do_not_drive"))
            po = bool(r.get("park_outside"))
            if dnd:
                do_not_drive_count += 1
            if po:
                park_outside_count += 1
            summary_txt = str(r.get("subject") or r.get("defect_summary") or "")
            remedy_txt = str(r.get("remedy") or "")
            recall_link = r.get("recall_link")
            recalls.append(
                VehicleRecallSummary(
                    campaign_id=cid,
                    subject=str(r.get("subject") or ""),
                    defect_summary=str(r.get("defect_summary") or ""),
                    consequence=str(r.get("consequence") or ""),
                    remedy=remedy_txt,
                    report_date=r.get("report_date"),
                    units_affected=(
                        int(r["units_affected"])
                        if isinstance(r.get("units_affected"), int)
                        else None
                    ),
                    do_not_drive=dnd,
                    park_outside=po,
                    recall_link=recall_link,
                    components=[str(c) for c in (r.get("components") or []) if c],
                )
            )
            if dnd:
                urgent_advisories.append(
                    UrgentAdvisory(
                        advisory_type="DO_NOT_DRIVE",
                        campaign_id=cid,
                        summary=summary_txt,
                        remedy=remedy_txt,
                        source_url=recall_link,
                        vehicle_keys=[vk],
                    )
                )
            if po:
                urgent_advisories.append(
                    UrgentAdvisory(
                        advisory_type="PARK_OUTSIDE",
                        campaign_id=cid,
                        summary=summary_txt,
                        remedy=remedy_txt,
                        source_url=recall_link,
                        vehicle_keys=[vk],
                    )
                )

        # Investigations
        investigations: list[VehicleInvestigationSummary] = []
        open_inv_count = 0
        for r in inv_rows:
            act = str(r.get("action_number") or "")
            if not act:
                continue
            status_str = str(r.get("status") or "")
            if status_str.strip().upper() == "OPEN":
                open_inv_count += 1
            investigations.append(
                VehicleInvestigationSummary(
                    action_number=act,
                    inv_type=str(r.get("inv_type") or ""),
                    status=status_str,
                    open_date=r.get("open_date"),
                    close_date=r.get("close_date"),
                    subject=str(r.get("subject") or ""),
                )
            )

        # TSB count
        tsb_count = int(tsb_rows[0].get("tsb_count") or 0) if tsb_rows else 0

        # Shared-powertrain sibling risks
        pt_risks: list[SharedPowertrainRisk] = []
        total_peer_recalls = 0
        total_peer_urgent = 0
        for r in pt_rows:
            peer_vk = str(r.get("peer_vehicle_key") or "")
            if not peer_vk:
                continue
            prc = int(r.get("peer_recall_count") or 0)
            puc = int(r.get("peer_urgent_count") or 0)
            pic = int(r.get("peer_investigation_count") or 0)
            total_peer_recalls += prc
            total_peer_urgent += puc
            pt_risks.append(
                SharedPowertrainRisk(
                    peer_vehicle_key=peer_vk,
                    shared_signature=str(r.get("shared_signature") or ""),
                    powertrain_kind=str(r.get("powertrain_kind") or "powertrain"),
                    peer_recall_count=prc,
                    peer_urgent_count=puc,
                    peer_investigation_count=pic,
                    sample_campaigns=[
                        str(c) for c in (r.get("sample_campaigns") or []) if c
                    ],
                )
            )

        closed_inv_count = max(0, len(investigations) - open_inv_count)
        score, risk_tier = compute_safety_score(
            do_not_drive_count=do_not_drive_count,
            park_outside_count=park_outside_count,
            recall_count=len(recalls),
            open_investigation_count=open_inv_count,
            closed_investigation_count=closed_inv_count,
            total_complaints=total_complaints,
            total_crashes=total_crashes,
            total_fires=total_fires,
            total_deaths=total_deaths,
            peer_urgent_count=total_peer_urgent,
            peer_recall_count=total_peer_recalls,
        )

        return VehicleSafetyProfile(
            vehicle_key=str(meta.get("vehicle_key") or vk),
            make=str(meta.get("make") or make),
            model=str(meta.get("model") or model),
            year=int(meta.get("year") or year),
            found_in_graph=True,
            fuel_types=[str(x) for x in (meta.get("fuel_types") or []) if x],
            drive_types=[str(x) for x in (meta.get("drive_types") or []) if x],
            vclasses=[str(x) for x in (meta.get("vclasses") or []) if x],
            mpg_comb_min=(
                int(meta["mpg_comb_min"])
                if isinstance(meta.get("mpg_comb_min"), int)
                else None
            ),
            mpg_comb_max=(
                int(meta["mpg_comb_max"])
                if isinstance(meta.get("mpg_comb_max"), int)
                else None
            ),
            is_ev_available=bool(meta.get("is_ev_available")),
            safety_score=score,
            risk_tier=risk_tier,
            recall_count=len(recalls),
            urgent_advisory_count=len(urgent_advisories),
            do_not_drive_count=do_not_drive_count,
            park_outside_count=park_outside_count,
            investigation_count=len(investigations),
            open_investigation_count=open_inv_count,
            tsb_count=tsb_count,
            total_complaints=total_complaints,
            total_crashes=total_crashes,
            total_fires=total_fires,
            total_injuries=total_injuries,
            total_deaths=total_deaths,
            urgent_advisories=urgent_advisories,
            recalls=recalls,
            investigations=investigations,
            top_defect_components=all_defects[:10],
            shared_powertrain_risks=pt_risks,
            shared_powertrain_peer_count=len(pt_risks),
            shared_powertrain_recall_count=total_peer_recalls,
            ncap_rating=ncap_rating,
        )

    async def compare_vehicles(
        self, vehicles: list[CompareVehicleInput]
    ) -> VehicleCompareResponse:
        """Compare 2–3 vehicles concurrently and return a full scorecard + Markdown report."""
        profiles = list(
            await asyncio.gather(*(self.fetch_vehicle_profile(v) for v in vehicles))
        )
        recommended_key, verdict = build_verdict(profiles)
        highlights = build_comparison_highlights(profiles)
        compared_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        response = VehicleCompareResponse(
            compared_at=compared_at,
            data_as_of=self._data_as_of,
            vehicles=profiles,
            recommended_vehicle_key=recommended_key,
            verdict_summary=verdict,
            highlights=highlights,
            disclaimers=list(COMPARISON_DISCLAIMERS),
        )
        response.markdown_report = render_comparison_markdown(response)
        return response
