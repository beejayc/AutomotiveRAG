"""Section 3.4: Fan-in Deduplication (Complaints, Recalls, TSBs, Investigations).

Collapses multi-row NHTSA flat files into canonical entity-level records using
Section 3.3 canonicalizers:
- Complaints: filter ``PROD_TYPE == 'V'`` first -> group by ``ODINO``
- Recalls: filter ``RCLTYPECD == 'V'`` first -> group by canonical ``campaign_id``
- TSBs: group strictly by ``NHTSA ID Number`` + compute deterministic ``pdf_url``
- Investigations: group by ``NHTSA ACTION NUMBER`` + aggregate normalized ``linked_campaign_ids[]``
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from ingestion.canonicalizer import (
    canonicalize_campaign_id,
    canonicalize_component,
    canonicalize_vehicle,
    derive_investigation_fields,
)


@dataclass
class DedupStats:
    """Accounting metrics for a Section 3.4 fan-in deduplication pass."""

    dataset: str
    input_rows: int = 0
    dropped_non_vehicle: int = 0
    dropped_missing_key: int = 0
    output_records: int = 0

    @property
    def fan_in_ratio(self) -> float:
        if self.output_records == 0:
            return 0.0
        return round(self.input_rows / self.output_records, 2)


def _pick_longer(existing: str | None, candidate: str | None) -> str | None:
    if not candidate:
        return existing
    if not existing or len(candidate) > len(existing):
        return candidate
    return existing


def _or_bool(existing: bool | None, candidate: bool | None) -> bool:
    return bool(existing) or bool(candidate)


def _max_int(existing: int | None, candidate: int | None) -> int | None:
    if candidate is None:
        return existing
    if existing is None:
        return candidate
    return max(existing, candidate)


def build_tsb_pdf_url(
    nhtsa_id: str | None,
    date_added_iso: str | None,
    mfr_comm_date_iso: str | None = None,
) -> str | None:
    """Compute deterministic NHTSA TSB PDF URL per Section 3.4.

    Format: ``https://static.nhtsa.gov/odi/tsbs/{YYYY}/MC-{NHTSA_ID}-0001.pdf``
    """
    if not nhtsa_id:
        return None
    date_src = date_added_iso or mfr_comm_date_iso
    if not date_src or len(date_src) < 4 or not date_src[:4].isdigit():
        return None
    yyyy = date_src[:4]
    return f"https://static.nhtsa.gov/odi/tsbs/{yyyy}/MC-{nhtsa_id.strip()}-0001.pdf"


# ---------------------------------------------------------------------------
# 1. Complaints Fan-in Deduplication (PROD_TYPE == 'V' -> GROUP BY ODINO)
# ---------------------------------------------------------------------------


def deduplicate_complaints(
    rows: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], DedupStats]:
    """Filter ``PROD_TYPE == 'V'`` first, then fan-in deduplicate by ``ODINO``."""
    stats = DedupStats(dataset="complaints")
    groups: dict[str, dict[str, Any]] = {}

    for row in rows:
        stats.input_rows += 1
        prod_type = (row.get("prod_type") or "").strip().upper()
        if prod_type != "V":
            stats.dropped_non_vehicle += 1
            continue

        odino = (row.get("odino") or "").strip()
        if not odino:
            stats.dropped_missing_key += 1
            continue

        vehicle = canonicalize_vehicle(
            row.get("make_raw"), row.get("model_raw"), row.get("model_year")
        )
        comp = canonicalize_component(row.get("comp_desc"))

        acc = groups.get(odino)
        if acc is None:
            acc = {
                "odino": odino,
                "cmpl_ids": set(),
                "make": vehicle.make if vehicle else None,
                "model": vehicle.model if vehicle else None,
                "model_year": vehicle.year if vehicle else row.get("model_year"),
                "vehicle_key": vehicle.vehicle_key if vehicle else None,
                "component_ids": set(),
                "component_l1s": set(),
                "has_unknown_component": False,
                "crash": False,
                "fire": False,
                "injured": None,
                "deaths": None,
                "occurrences": None,
                "veh_speed": None,
                "police_rpt": False,
                "medical_attn": False,
                "vehicles_towed": False,
                "orig_owner": False,
                "state": row.get("state"),
                "state_of_incident": row.get("state_of_incident"),
                "vehicle_operator": row.get("vehicle_operator"),
                "vin_prefix": row.get("vin_prefix"),
                "event_date_iso": row.get("event_date_iso"),
                "event_date_int": row.get("event_date_int"),
                "ldate_iso": row.get("ldate_iso"),
                "ldate_int": row.get("ldate_int"),
                "miles": row.get("miles"),
                "mileage_valid": bool(row.get("mileage_valid")),
                "mileage_is_zero": bool(row.get("mileage_is_zero")),
                "cdescr": row.get("cdescr"),
                "cmpl_type": row.get("cmpl_type"),
                "drive_train": row.get("drive_train"),
                "fuel_type": row.get("fuel_type"),
                "trans_type": row.get("trans_type"),
            }
            groups[odino] = acc

        if cmpl_id := row.get("cmpl_id"):
            acc["cmpl_ids"].add(str(cmpl_id).strip())
        if comp is not None:
            acc["component_ids"].add(comp.component_id)
            acc["component_l1s"].add(comp.l1)
            if comp.is_unknown:
                acc["has_unknown_component"] = True

        # Fill missing scalar attributes if later row has them
        if acc["vehicle_key"] is None and vehicle is not None:
            acc["make"] = vehicle.make
            acc["model"] = vehicle.model
            acc["model_year"] = vehicle.year
            acc["vehicle_key"] = vehicle.vehicle_key
        if acc["event_date_iso"] is None and row.get("event_date_iso"):
            acc["event_date_iso"] = row.get("event_date_iso")
            acc["event_date_int"] = row.get("event_date_int")
        if acc["ldate_iso"] is None and row.get("ldate_iso"):
            acc["ldate_iso"] = row.get("ldate_iso")
            acc["ldate_int"] = row.get("ldate_int")
        if not acc["mileage_valid"] and row.get("mileage_valid"):
            acc["miles"] = row.get("miles")
            acc["mileage_valid"] = True
            acc["mileage_is_zero"] = False
        if acc["state_of_incident"] is None and row.get("state_of_incident"):
            acc["state_of_incident"] = row.get("state_of_incident")
        if acc["vehicle_operator"] is None and row.get("vehicle_operator"):
            acc["vehicle_operator"] = row.get("vehicle_operator")

        acc["crash"] = _or_bool(acc["crash"], row.get("crash"))
        acc["fire"] = _or_bool(acc["fire"], row.get("fire"))
        acc["police_rpt"] = _or_bool(acc["police_rpt"], row.get("police_rpt"))
        acc["medical_attn"] = _or_bool(acc["medical_attn"], row.get("medical_attn"))
        acc["vehicles_towed"] = _or_bool(acc["vehicles_towed"], row.get("vehicles_towed"))
        acc["orig_owner"] = _or_bool(acc["orig_owner"], row.get("orig_owner"))
        acc["injured"] = _max_int(acc["injured"], row.get("injured"))
        acc["deaths"] = _max_int(acc["deaths"], row.get("deaths"))
        acc["occurrences"] = _max_int(acc["occurrences"], row.get("occurrences"))
        acc["veh_speed"] = _max_int(acc["veh_speed"], row.get("veh_speed"))
        acc["cdescr"] = _pick_longer(acc["cdescr"], row.get("cdescr"))

    results: list[dict[str, Any]] = []
    for odino in sorted(groups):
        rec = groups[odino]
        rec["cmpl_ids"] = sorted(rec["cmpl_ids"])
        rec["component_ids"] = sorted(rec["component_ids"])
        rec["component_l1s"] = sorted(rec["component_l1s"])
        results.append(rec)

    stats.output_records = len(results)
    return results, stats


# ---------------------------------------------------------------------------
# 2. Recalls Fan-in Deduplication (RCLTYPECD == 'V' -> GROUP BY campaign_id)
# ---------------------------------------------------------------------------


def deduplicate_recalls(
    rows: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], DedupStats]:
    """Filter ``RCLTYPECD == 'V'`` first, then group by canonical ``campaign_id``."""
    stats = DedupStats(dataset="recalls")
    groups: dict[str, dict[str, Any]] = {}

    for row in rows:
        stats.input_rows += 1
        rcl_type = (row.get("rcl_type_cd") or "").strip().upper()
        if rcl_type != "V":
            stats.dropped_non_vehicle += 1
            continue

        camp = canonicalize_campaign_id(row.get("campno"))
        if camp is None:
            stats.dropped_missing_key += 1
            continue

        vehicle = canonicalize_vehicle(
            row.get("make_raw"), row.get("model_raw"), row.get("model_year")
        )
        comp = canonicalize_component(row.get("comp_name"))

        acc = groups.get(camp.campaign_id)
        if acc is None:
            acc = {
                "campaign_id": camp.campaign_id,
                "campaign_id_9": camp.campaign_id_9,
                "record_ids": set(),
                "affected_vehicle_keys": set(),
                "makes": set(),
                "models": set(),
                "years": set(),
                "component_ids": set(),
                "component_l1s": set(),
                "mfr_part_numbers": set(),
                "mfg_campaign_numbers": set(),
                "units_affected": None,
                "influenced_by": row.get("influenced_by"),
                "fmvss": row.get("fmvss"),
                "report_date_iso": row.get("rcdate_iso"),
                "report_date_int": row.get("rcdate_int"),
                "odate_iso": row.get("odate_iso"),
                "odate_int": row.get("odate_int"),
                "do_not_drive": False,
                "park_outside": False,
                "desc_defect": row.get("desc_defect"),
                "consequence_defect": row.get("consequence_defect"),
                "corrective_action": row.get("corrective_action"),
                "notes": row.get("notes"),
            }
            groups[camp.campaign_id] = acc

        if (rid := row.get("record_id")) is not None:
            acc["record_ids"].add(rid)
        if vehicle is not None:
            acc["affected_vehicle_keys"].add(vehicle.vehicle_key)
            acc["makes"].add(vehicle.make)
            acc["models"].add(vehicle.model)
            acc["years"].add(vehicle.year)
        if comp is not None:
            acc["component_ids"].add(comp.component_id)
            acc["component_l1s"].add(comp.l1)
        if ptno := row.get("mfr_comp_ptno"):
            acc["mfr_part_numbers"].add(ptno)
        if mfg_cno := row.get("mfg_camp_no"):
            acc["mfg_campaign_numbers"].add(mfg_cno)

        acc["units_affected"] = _max_int(acc["units_affected"], row.get("pot_aff"))
        acc["do_not_drive"] = _or_bool(acc["do_not_drive"], row.get("do_not_drive"))
        acc["park_outside"] = _or_bool(acc["park_outside"], row.get("park_outside"))
        acc["desc_defect"] = _pick_longer(acc["desc_defect"], row.get("desc_defect"))
        acc["consequence_defect"] = _pick_longer(
            acc["consequence_defect"], row.get("consequence_defect")
        )
        acc["corrective_action"] = _pick_longer(
            acc["corrective_action"], row.get("corrective_action")
        )
        acc["notes"] = _pick_longer(acc["notes"], row.get("notes"))

        if acc["report_date_iso"] is None and row.get("rcdate_iso"):
            acc["report_date_iso"] = row.get("rcdate_iso")
            acc["report_date_int"] = row.get("rcdate_int")
        if acc["odate_iso"] is None and row.get("odate_iso"):
            acc["odate_iso"] = row.get("odate_iso")
            acc["odate_int"] = row.get("odate_int")
        if acc["influenced_by"] is None and row.get("influenced_by"):
            acc["influenced_by"] = row.get("influenced_by")
        if acc["fmvss"] is None and row.get("fmvss"):
            acc["fmvss"] = row.get("fmvss")

    results: list[dict[str, Any]] = []
    for cid in sorted(groups):
        rec = groups[cid]
        rec["record_ids"] = sorted(rec["record_ids"])
        rec["affected_vehicle_keys"] = sorted(rec["affected_vehicle_keys"])
        rec["makes"] = sorted(rec["makes"])
        rec["models"] = sorted(rec["models"])
        rec["years"] = sorted(rec["years"])
        rec["component_ids"] = sorted(rec["component_ids"])
        rec["component_l1s"] = sorted(rec["component_l1s"])
        rec["mfr_part_numbers"] = sorted(rec["mfr_part_numbers"])
        rec["mfg_campaign_numbers"] = sorted(rec["mfg_campaign_numbers"])
        results.append(rec)

    stats.output_records = len(results)
    return results, stats


# ---------------------------------------------------------------------------
# 3. TSBs Fan-in Deduplication (GROUP BY NHTSA ID Number + deterministic pdf_url)
# ---------------------------------------------------------------------------


def deduplicate_tsbs(
    rows: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], DedupStats]:
    """Group strictly by ``NHTSA ID Number`` and compute deterministic ``pdf_url``."""
    stats = DedupStats(dataset="tsbs")
    groups: dict[str, dict[str, Any]] = {}

    for row in rows:
        stats.input_rows += 1
        nhtsa_id = (row.get("nhtsa_id") or "").strip()
        if not nhtsa_id:
            stats.dropped_missing_key += 1
            continue

        vehicle = canonicalize_vehicle(
            row.get("make_raw"), row.get("model_raw"), row.get("model_year")
        )
        comp = canonicalize_component(row.get("comp_name"))

        acc = groups.get(nhtsa_id)
        if acc is None:
            date_added_iso = row.get("date_added_iso")
            mfr_comm_iso = row.get("mfr_comm_date_iso")
            acc = {
                "nhtsa_id": nhtsa_id,
                "tsb_doc_id": row.get("tsb_doc_id"),
                "comm_type": row.get("comm_type"),
                "date_added_iso": date_added_iso,
                "date_added_int": row.get("date_added_int"),
                "mfr_comm_date_iso": mfr_comm_iso,
                "mfr_comm_date_int": row.get("mfr_comm_date_int"),
                "mfr_campaign_sw_id": row.get("mfr_campaign_sw_id"),
                "pdf_url": build_tsb_pdf_url(nhtsa_id, date_added_iso, mfr_comm_iso),
                "affected_vehicle_keys": set(),
                "makes": set(),
                "models": set(),
                "years": set(),
                "component_ids": set(),
                "component_l1s": set(),
                "summary": row.get("summary"),
            }
            groups[nhtsa_id] = acc

        if vehicle is not None:
            acc["affected_vehicle_keys"].add(vehicle.vehicle_key)
            acc["makes"].add(vehicle.make)
            acc["models"].add(vehicle.model)
            acc["years"].add(vehicle.year)
        if comp is not None:
            acc["component_ids"].add(comp.component_id)
            acc["component_l1s"].add(comp.l1)

        if acc["tsb_doc_id"] is None and row.get("tsb_doc_id"):
            acc["tsb_doc_id"] = row.get("tsb_doc_id")
        if acc["comm_type"] is None and row.get("comm_type"):
            acc["comm_type"] = row.get("comm_type")
        if acc["mfr_campaign_sw_id"] is None and row.get("mfr_campaign_sw_id"):
            acc["mfr_campaign_sw_id"] = row.get("mfr_campaign_sw_id")
        if acc["date_added_iso"] is None and row.get("date_added_iso"):
            acc["date_added_iso"] = row.get("date_added_iso")
            acc["date_added_int"] = row.get("date_added_int")
        if acc["pdf_url"] is None:
            acc["pdf_url"] = build_tsb_pdf_url(
                nhtsa_id, acc["date_added_iso"], acc["mfr_comm_date_iso"]
            )
        acc["summary"] = _pick_longer(acc["summary"], row.get("summary"))

    results: list[dict[str, Any]] = []
    for nid in sorted(groups):
        rec = groups[nid]
        rec["affected_vehicle_keys"] = sorted(rec["affected_vehicle_keys"])
        rec["makes"] = sorted(rec["makes"])
        rec["models"] = sorted(rec["models"])
        rec["years"] = sorted(rec["years"])
        rec["component_ids"] = sorted(rec["component_ids"])
        rec["component_l1s"] = sorted(rec["component_l1s"])
        results.append(rec)

    stats.output_records = len(results)
    return results, stats


# ---------------------------------------------------------------------------
# 4. Investigations Fan-in Deduplication (GROUP BY NHTSA ACTION NUMBER)
# ---------------------------------------------------------------------------


def deduplicate_investigations(
    rows: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], DedupStats]:
    """Group by ``NHTSA ACTION NUMBER`` and aggregate vehicles, components & normalized recalls."""
    stats = DedupStats(dataset="investigations")
    groups: dict[str, dict[str, Any]] = {}

    for row in rows:
        stats.input_rows += 1
        meta = derive_investigation_fields(row.get("action_number"), row.get("cdate_iso"))
        if meta is None:
            stats.dropped_missing_key += 1
            continue

        vehicle = canonicalize_vehicle(
            row.get("make_raw"), row.get("model_raw"), row.get("model_year")
        )
        comp = canonicalize_component(row.get("comp_name"))
        camp = canonicalize_campaign_id(row.get("campno"))

        acc = groups.get(meta.action_number)
        if acc is None:
            acc = {
                "action_number": meta.action_number,
                "inv_type": meta.inv_type,
                "status": meta.status,
                "open_date_iso": row.get("odate_iso"),
                "open_date_int": row.get("odate_int"),
                "close_date_iso": row.get("cdate_iso"),
                "close_date_int": row.get("cdate_int"),
                "affected_vehicle_keys": set(),
                "makes": set(),
                "models": set(),
                "years": set(),
                "component_ids": set(),
                "component_l1s": set(),
                "linked_campaign_ids": set(),
                "subject": row.get("subject"),
                "summary": row.get("summary"),
            }
            groups[meta.action_number] = acc

        if vehicle is not None:
            acc["affected_vehicle_keys"].add(vehicle.vehicle_key)
            acc["makes"].add(vehicle.make)
            acc["models"].add(vehicle.model)
            acc["years"].add(vehicle.year)
        if comp is not None:
            acc["component_ids"].add(comp.component_id)
            acc["component_l1s"].add(comp.l1)
        if camp is not None:
            acc["linked_campaign_ids"].add(camp.campaign_id)

        if acc["close_date_iso"] is None and row.get("cdate_iso"):
            acc["close_date_iso"] = row.get("cdate_iso")
            acc["close_date_int"] = row.get("cdate_int")
            acc["status"] = "CLOSED"
        if acc["open_date_iso"] is None and row.get("odate_iso"):
            acc["open_date_iso"] = row.get("odate_iso")
            acc["open_date_int"] = row.get("odate_int")
        acc["subject"] = _pick_longer(acc["subject"], row.get("subject"))
        acc["summary"] = _pick_longer(acc["summary"], row.get("summary"))

    results: list[dict[str, Any]] = []
    for act in sorted(groups):
        rec = groups[act]
        rec["affected_vehicle_keys"] = sorted(rec["affected_vehicle_keys"])
        rec["makes"] = sorted(rec["makes"])
        rec["models"] = sorted(rec["models"])
        rec["years"] = sorted(rec["years"])
        rec["component_ids"] = sorted(rec["component_ids"])
        rec["component_l1s"] = sorted(rec["component_l1s"])
        rec["linked_campaign_ids"] = sorted(rec["linked_campaign_ids"])
        results.append(rec)

    stats.output_records = len(results)
    return results, stats
