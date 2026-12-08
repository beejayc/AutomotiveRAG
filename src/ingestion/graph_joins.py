"""Pure join, aggregation, and integrity helpers for Gold Knowledge Graph tables.

Implements the Silver -> Gold cross-dataset graph joins defined in
``designdocs/schema.md`` (Section 3.2):
- ``B7``: EPA multi-powertrain vehicle rollup + EV guard + NHTSA-only vehicle merge
- ``G1``: Manufacturer -> Vehicle canonical nodes & edges
- ``G2``: ``EDGES_VEHICLE_DEFECT_STATS`` aggregated complaint rollups (excl. UNKNOWN)
- ``G5``: ``EDGES_INV_RECALL`` normalized campaign ID join (6-char & 9-char -> ``YYV-NNN``)
- ``G7``: ``EDGES_DTC_COMPONENT`` deterministic SAE J2012 taxonomy + OBDex keyword bridge
- ``G8a`` / ``G8b``: ``EDGES_VEHICLE_POWERTRAIN`` ICE/Hybrid & EV shared-powertrain edges
- ``G10``: 100% Referential Integrity Gate + Neo4j AuraDB Free-Tier Cap Gate
"""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from typing import Any, Iterable, Mapping

from ingestion.canonicalizer import (
    EV_GUARDED_BASE_MODELS,
    OEM_ALIAS_MAP,
    UNKNOWN_COMPONENT_LABELS,
    canonicalize_campaign_id,
    canonicalize_component,
    canonicalize_vehicle,
    derive_dtc_taxonomy,
)
from ingestion.config import TARGET_OEMS
from ingestion.graph_schema import (
    AURADB_MAX_NODES,
    AURADB_MAX_RELATIONSHIPS,
    EDGE_FOREIGN_KEYS,
    EDGE_TABLE_SCHEMAS,
    NODE_PRIMARY_KEYS,
    NODE_TABLE_SCHEMAS,
)

# Canonical unknown component IDs derived from UNKNOWN_COMPONENT_LABELS
_UNKNOWN_COMPONENT_IDS: frozenset[str] = frozenset(
    comp.component_id
    for label in UNKNOWN_COMPONENT_LABELS
    if (comp := canonicalize_component(label)) is not None
)

# Display-friendly OEM names for canonical mfr_id values
_OEM_DISPLAY_NAMES: dict[str, str] = {
    "TOYOTA": "Toyota",
    "HONDA": "Honda",
    "FORD": "Ford",
    "CHEVROLET": "Chevrolet",
    "TESLA": "Tesla",
    "HYUNDAI": "Hyundai",
    "KIA": "Kia",
    "SUBARU": "Subaru",
}

# ---------------------------------------------------------------------------
# G1: Manufacturer Nodes
# ---------------------------------------------------------------------------


def build_manufacturer_nodes(
    makes: Iterable[str] = TARGET_OEMS,
    *,
    raw_aliases_by_make: Mapping[str, Iterable[str]] | None = None,
) -> list[dict[str, Any]]:
    """Build ``nodes_manufacturer`` rows for canonical OEMs."""
    alias_sets: dict[str, set[str]] = defaultdict(set)
    for raw_alias, canonical in OEM_ALIAS_MAP.items():
        alias_sets[canonical].add(raw_alias)

    canonical_makes = {m.strip().upper() for m in makes if m and m.strip()}
    if raw_aliases_by_make:
        for make, aliases in raw_aliases_by_make.items():
            m_clean = make.strip().upper()
            canonical_makes.add(m_clean)
            for alias in aliases:
                if alias and alias.strip():
                    alias_sets[m_clean].add(alias.strip().upper())

    nodes: list[dict[str, Any]] = []
    for mfr_id in sorted(canonical_makes):
        aliases = sorted(alias_sets.get(mfr_id, {mfr_id}) | {mfr_id})
        nodes.append(
            {
                "mfr_id": mfr_id,
                "name_canonical": _OEM_DISPLAY_NAMES.get(mfr_id, mfr_id.title()),
                "raw_aliases": aliases,
            }
        )
    return nodes


# ---------------------------------------------------------------------------
# B7 & G8a / G8b: EPA Powertrain Signatures, Vehicle Nodes & Shared Powertrain Edges
# ---------------------------------------------------------------------------


def _build_powertrain_signature(epa_row: Mapping[str, Any], make: str) -> tuple[str, str] | None:
    """Derive ``(shared_signature, powertrain_kind)`` per G8a (ICE/Hybrid) or G8b (EV).

    Returns ``None`` when required attributes are missing so incomplete EPA rows
    never generate false cross-platform matches.
    """
    fuel = (epa_row.get("fuel_type1") or "").strip()
    drive = (epa_row.get("drive") or "").strip()
    if not fuel or not drive:
        return None

    # G8b: Electric vehicles require explicit non-null evMotor
    if fuel.lower() == "electricity":
        ev_motor = (epa_row.get("ev_motor") or "").strip()
        if not ev_motor:
            return None
        return (f"{make}|EV|{ev_motor}|{drive}", "ev")

    # G8a: ICE / Hybrid require both cylinders AND displ
    cylinders = epa_row.get("cylinders")
    displ = epa_row.get("displ")
    if cylinders is None or displ is None:
        return None
    try:
        cyl_int = int(cylinders)
        displ_val = round(float(displ), 1)
    except (TypeError, ValueError):
        return None
    if cyl_int <= 0 or displ_val <= 0.0:
        return None
    return (f"{make}|{cyl_int}cyl|{displ_val:.1f}L|{fuel}|{drive}", "ice_hybrid")


def build_vehicle_nodes_from_epa_and_nhtsa(
    epa_records: Iterable[Mapping[str, Any]],
    nhtsa_vehicle_keys: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Build ``nodes_vehicle`` by rolling up multi-powertrain EPA specs + NHTSA-only keys.

    Applies the EV-variant guard (``EV_GUARDED_BASE_MODELS`` via
    ``canonicalize_vehicle``) so ``BLAZER`` (ICE) and ``BLAZER EV`` never collide.
    """
    _ = EV_GUARDED_BASE_MODELS  # Documented invariant enforced inside canonicalize_vehicle
    vehicles: dict[str, dict[str, Any]] = {}

    for rec in epa_records:
        veh = canonicalize_vehicle(
            rec.get("make_raw"),
            rec.get("model_raw"),
            rec.get("model_year"),
            base_model=rec.get("base_model"),
            atv_type=rec.get("atv_type"),
        )
        if veh is None:
            continue

        acc = vehicles.get(veh.vehicle_key)
        if acc is None:
            acc = {
                "vehicle_key": veh.vehicle_key,
                "make": veh.make,
                "model": veh.model,
                "year": veh.year,
                "vclasses": set(),
                "fuel_types": set(),
                "drive_types": set(),
                "powertrain_signatures": set(),
                "mpg_values": [],
                "is_ev_available": False,
            }
            vehicles[veh.vehicle_key] = acc

        if vclass := (rec.get("vclass") or "").strip():
            acc["vclasses"].add(vclass)
        if fuel := (rec.get("fuel_type1") or "").strip():
            acc["fuel_types"].add(fuel)
            if fuel.lower() == "electricity":
                acc["is_ev_available"] = True
        if drive := (rec.get("drive") or "").strip():
            acc["drive_types"].add(drive)
        if (rec.get("atv_type") or "").strip().upper() == "EV":
            acc["is_ev_available"] = True

        sig_info = _build_powertrain_signature(rec, veh.make)
        if sig_info is not None:
            acc["powertrain_signatures"].add(sig_info[0])

        comb08 = rec.get("comb08")
        if isinstance(comb08, int) and comb08 > 0:
            acc["mpg_values"].append(comb08)

    # Merge any NHTSA-only in-scope vehicle_keys not present in EPA
    for vkey in nhtsa_vehicle_keys:
        if not vkey or vkey in vehicles:
            continue
        parts = vkey.split("|")
        if len(parts) != 3:
            continue
        make, model, year_str = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if not make or not model or not year_str.isdigit():
            continue
        vehicles[vkey] = {
            "vehicle_key": vkey,
            "make": make,
            "model": model,
            "year": int(year_str),
            "vclasses": set(),
            "fuel_types": set(),
            "drive_types": set(),
            "powertrain_signatures": set(),
            "mpg_values": [],
            "is_ev_available": False,
        }

    result: list[dict[str, Any]] = []
    for vkey in sorted(vehicles):
        acc = vehicles[vkey]
        mpgs = acc["mpg_values"]
        result.append(
            {
                "vehicle_key": acc["vehicle_key"],
                "make": acc["make"],
                "model": acc["model"],
                "year": acc["year"],
                "vclasses": sorted(acc["vclasses"]),
                "fuel_types": sorted(acc["fuel_types"]),
                "drive_types": sorted(acc["drive_types"]),
                "powertrain_signatures": sorted(acc["powertrain_signatures"]),
                "mpg_comb_min": min(mpgs) if mpgs else None,
                "mpg_comb_max": max(mpgs) if mpgs else None,
                "is_ev_available": bool(acc["is_ev_available"]),
            }
        )
    return result


def build_powertrain_edges(
    epa_records: Iterable[Mapping[str, Any]],
    *,
    valid_vehicle_keys: set[str] | frozenset[str] | None = None,
    max_year_gap: int = 2,
) -> list[dict[str, Any]]:
    """Build ``edges_vehicle_powertrain`` implementing **G8a** (ICE/Hybrid) and **G8b** (EV).

    Invariants:
    - Same ``make`` and exact powertrain signature (ICE/Hybrid or EV with non-null ``evMotor``).
    - Cross-model only: ``model_a != model_b``.
    - Year proximity: ``abs(year_a - year_b) <= max_year_gap`` (default 2).
    - Undirected canonical ordering: ``vehicle_a < vehicle_b``.
    """
    # Group unique vehicles by (shared_signature, powertrain_kind)
    groups: dict[tuple[str, str], dict[str, tuple[str, int]]] = defaultdict(dict)

    for rec in epa_records:
        veh = canonicalize_vehicle(
            rec.get("make_raw"),
            rec.get("model_raw"),
            rec.get("model_year"),
            base_model=rec.get("base_model"),
            atv_type=rec.get("atv_type"),
        )
        if veh is None:
            continue
        if valid_vehicle_keys is not None and veh.vehicle_key not in valid_vehicle_keys:
            continue

        sig_info = _build_powertrain_signature(rec, veh.make)
        if sig_info is None:
            continue
        groups[sig_info][veh.vehicle_key] = (veh.model, veh.year)

    seen_edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for (signature, kind), veh_map in groups.items():
        sorted_keys = sorted(veh_map.keys())
        for key_a, key_b in combinations(sorted_keys, 2):
            model_a, year_a = veh_map[key_a]
            model_b, year_b = veh_map[key_b]
            if model_a == model_b:
                continue
            if abs(year_a - year_b) > max_year_gap:
                continue
            edge_key = (key_a, key_b, signature)
            if edge_key not in seen_edges:
                seen_edges[edge_key] = {
                    "vehicle_a": key_a,
                    "vehicle_b": key_b,
                    "shared_signature": signature,
                    "powertrain_kind": kind,
                }

    return [seen_edges[k] for k in sorted(seen_edges)]


# ---------------------------------------------------------------------------
# G2: Aggregated Vehicle Defect Stats Edges (Complaints Rollup)
# ---------------------------------------------------------------------------


def build_vehicle_defect_stats_edges(
    deduped_complaints: Iterable[Mapping[str, Any]],
    *,
    valid_vehicle_keys: set[str] | frozenset[str] | None = None,
    valid_component_ids: set[str] | frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Build ``edges_vehicle_defect_stats`` (**G2**) from deduplicated complaints.

    Groups by ``(vehicle_key, component_id)`` over exploded ``component_ids[]``,
    excluding ``UNKNOWN OR OTHER`` (and any other unknown component IDs).
    Computes ``avg_mileage_valid`` strictly over complaints with ``mileage_valid=True``
    and ``miles > 0``.
    """
    agg: dict[tuple[str, str], dict[str, Any]] = {}

    for rec in deduped_complaints:
        vkey = rec.get("vehicle_key")
        if not vkey:
            continue
        if valid_vehicle_keys is not None and vkey not in valid_vehicle_keys:
            continue

        odino = rec.get("odino")
        comp_ids = rec.get("component_ids") or []
        for comp_id in set(comp_ids):
            if not comp_id or comp_id in _UNKNOWN_COMPONENT_IDS:
                continue
            if valid_component_ids is not None and comp_id not in valid_component_ids:
                continue

            pair = (vkey, comp_id)
            bucket = agg.get(pair)
            if bucket is None:
                bucket = {
                    "seen_odinos": set(),
                    "complaint_count": 0,
                    "crash_count": 0,
                    "fire_count": 0,
                    "injury_count": 0,
                    "death_count": 0,
                    "towed_count": 0,
                    "medical_attn_count": 0,
                    "valid_mileage_sum": 0,
                    "valid_mileage_count": 0,
                    "latest_complaint_date": None,
                }
                agg[pair] = bucket

            # Guard against accidental duplicate ODINO rows in caller input
            if odino is not None:
                if odino in bucket["seen_odinos"]:
                    continue
                bucket["seen_odinos"].add(odino)

            bucket["complaint_count"] += 1
            if rec.get("crash"):
                bucket["crash_count"] += 1
            if rec.get("fire"):
                bucket["fire_count"] += 1
            if injured := rec.get("injured"):
                if isinstance(injured, int) and injured > 0:
                    bucket["injury_count"] += injured
            if deaths := rec.get("deaths"):
                if isinstance(deaths, int) and deaths > 0:
                    bucket["death_count"] += deaths
            if rec.get("vehicles_towed"):
                bucket["towed_count"] += 1
            if rec.get("medical_attn"):
                bucket["medical_attn_count"] += 1

            miles = rec.get("miles")
            if rec.get("mileage_valid") and isinstance(miles, int) and miles > 0:
                bucket["valid_mileage_sum"] += miles
                bucket["valid_mileage_count"] += 1

            ev_date = rec.get("event_date_int")
            if isinstance(ev_date, int):
                prev = bucket["latest_complaint_date"]
                if prev is None or ev_date > prev:
                    bucket["latest_complaint_date"] = ev_date

    edges: list[dict[str, Any]] = []
    for (vkey, comp_id) in sorted(agg):
        b = agg[(vkey, comp_id)]
        avg_miles = (
            round(b["valid_mileage_sum"] / b["valid_mileage_count"], 2)
            if b["valid_mileage_count"] > 0
            else None
        )
        edges.append(
            {
                "vehicle_key": vkey,
                "component_id": comp_id,
                "complaint_count": b["complaint_count"],
                "crash_count": b["crash_count"],
                "fire_count": b["fire_count"],
                "injury_count": b["injury_count"],
                "death_count": b["death_count"],
                "towed_count": b["towed_count"],
                "medical_attn_count": b["medical_attn_count"],
                "avg_mileage_valid": avg_miles,
                "latest_complaint_date": b["latest_complaint_date"],
            }
        )
    return edges


# ---------------------------------------------------------------------------
# G5: Investigation -> Recall Edges (Normalized Campaign ID Join)
# ---------------------------------------------------------------------------


def build_inv_recall_edges(
    deduped_investigations: Iterable[Mapping[str, Any]],
    recall_ids: Iterable[str],
) -> list[dict[str, Any]]:
    """Build ``edges_inv_recall`` (**G5**) using ``canonicalize_campaign_id``.

    Normalizes 6-char (``24V031``), 9-char (``24V031000``), and hyphenated
    (``24V-031``) campaign references onto canonical ``24V-031`` recall IDs.
    """
    valid_recalls: set[str] = set()
    for raw_rid in recall_ids:
        if not raw_rid:
            continue
        parsed = canonicalize_campaign_id(raw_rid)
        valid_recalls.add(parsed.campaign_id if parsed else raw_rid.strip().upper())

    seen_pairs: set[tuple[str, str]] = set()
    for inv in deduped_investigations:
        action_number = (inv.get("action_number") or "").strip().upper()
        if not action_number:
            continue

        candidates: list[str] = []
        if linked := inv.get("linked_campaign_ids"):
            candidates.extend(linked)
        if raw_camp := inv.get("campno"):
            candidates.append(raw_camp)

        for raw_cid in candidates:
            camp = canonicalize_campaign_id(raw_cid)
            if camp is not None and camp.campaign_id in valid_recalls:
                seen_pairs.add((action_number, camp.campaign_id))

    return [
        {"action_number": act, "campaign_id": cid}
        for act, cid in sorted(seen_pairs)
    ]


# ---------------------------------------------------------------------------
# G7: DTC -> Component Edges (SAE J2012 Taxonomy + OBDex Keyword Bridge)
# ---------------------------------------------------------------------------

# Ordered keyword rules mapping OBDex affected_components phrases -> candidate NHTSA L1 categories
_KEYWORD_TO_NHTSA_L1: tuple[tuple[tuple[str, ...], tuple[str, ...], float], ...] = (
    (
        ("FUEL", "INJECTOR", "OXYGEN SENSOR", "O2 SENSOR", "THROTTLE", "MASS AIR FLOW", "MAF", "MAP SENSOR", "EVAP", "PURGE", "CANISTER", "CATALYTIC", "EXHAUST", "EGR"),
        ("FUEL SYSTEM, GASOLINE", "FUEL/PROPULSION SYSTEM", "ENGINE AND ENGINE COOLING", "ENGINE"),
        0.88,
    ),
    (
        ("IGNITION", "SPARK PLUG", "COIL", "CAMSHAFT", "CRANKSHAFT", "CYLINDER", "ENGINE", "TURBO", "COOLANT", "THERMOSTAT", "OIL PRESSURE", "PISTON", "VALVE", "TIMING"),
        ("ENGINE", "ENGINE AND ENGINE COOLING"),
        0.88,
    ),
    (
        ("TRANSMISSION", "TORQUE CONVERTER", "CLUTCH", "GEARBOX", "SHIFT SOLENOID", "DRIVETRAIN", "AXLE", "DIFFERENTIAL", "TRANSFER CASE", "DRIVESHAFT"),
        ("POWER TRAIN",),
        0.90,
    ),
    (
        ("BRAKE", "ABS", "MASTER CYLINDER", "CALIPER", "WHEEL SPEED"),
        ("SERVICE BRAKES, HYDRAULIC", "SERVICE BRAKES"),
        0.90,
    ),
    (
        ("STEERING", "RACK AND PINION", "EPS", "TIE ROD"),
        ("STEERING",),
        0.90,
    ),
    (
        ("SUSPENSION", "SHOCK", "STRUT", "CONTROL ARM", "BALL JOINT"),
        ("SUSPENSION",),
        0.88,
    ),
    (
        ("AIRBAG", "AIR BAG", "SRS", "OCCUPANT", "CRASH SENSOR"),
        ("AIR BAGS",),
        0.90,
    ),
    (
        ("SEAT BELT", "SEATBELT", "PRETENSIONER"),
        ("SEAT BELTS",),
        0.90,
    ),
    (
        ("HIGH VOLTAGE", "HV BATTERY", "TRACTION BATTERY", "INVERTER", "CHARGER", "HYBRID", "ELECTRIC MOTOR"),
        ("ELECTRICAL SYSTEM", "POWER TRAIN"),
        0.86,
    ),
    (
        ("BATTERY", "ALTERNATOR", "STARTER", "ECU", "PCM", "ECM", "TCM", "BCM", "CAN BUS", "WIRING", "HARNESS", "FUSE", "RELAY", "MODULE", "SENSOR"),
        ("ELECTRICAL SYSTEM",),
        0.84,
    ),
    (
        ("HEADLIGHT", "HEADLAMP", "TAILLIGHT", "TURN SIGNAL", "LIGHTING", "LAMP"),
        ("EXTERIOR LIGHTING",),
        0.86,
    ),
    (
        ("CAMERA", "RADAR", "BLIND SPOT", "FORWARD COLLISION", "LANE", "ADAS", "CRUISE CONTROL"),
        ("FORWARD COLLISION AVOIDANCE", "BACK OVER PREVENTION", "LANE DEPARTURE", "VEHICLE SPEED CONTROL"),
        0.85,
    ),
    (
        ("TIRE", "TPMS", "WHEEL"),
        ("TIRES", "WHEELS"),
        0.85,
    ),
)

# Deterministic SAE J2012 subsystem -> ordered candidate NHTSA L1 categories + confidence
_SAE_SUBSYSTEM_TO_NHTSA_L1: dict[str, tuple[tuple[str, ...], float]] = {
    "Fuel-Air-Aux": (("FUEL SYSTEM, GASOLINE", "FUEL/PROPULSION SYSTEM", "ENGINE AND ENGINE COOLING", "ENGINE"), 0.72),
    "Fuel-Air": (("FUEL SYSTEM, GASOLINE", "FUEL/PROPULSION SYSTEM", "ENGINE AND ENGINE COOLING", "ENGINE"), 0.72),
    "Ignition-Misfire": (("ENGINE", "ENGINE AND ENGINE COOLING"), 0.75),
    "Emissions": (("ENGINE AND ENGINE COOLING", "FUEL SYSTEM, GASOLINE", "ENGINE"), 0.70),
    "Speed-Idle": (("VEHICLE SPEED CONTROL", "ENGINE"), 0.70),
    "Computer": (("ELECTRICAL SYSTEM",), 0.72),
    "Transmission": (("POWER TRAIN",), 0.75),
    "Hybrid-EV": (("ELECTRICAL SYSTEM", "POWER TRAIN"), 0.72),
    "Powertrain-Other": (("POWER TRAIN", "ENGINE"), 0.65),
    "Powertrain-Extended": (("POWER TRAIN", "ENGINE"), 0.65),
    "Chassis-Brakes-Steering": (("SERVICE BRAKES, HYDRAULIC", "SERVICE BRAKES", "STEERING", "SUSPENSION"), 0.68),
    "Body-Interior-Safety": (("ELECTRICAL SYSTEM", "AIR BAGS", "STRUCTURE"), 0.62),
    "Network-Communication": (("ELECTRICAL SYSTEM",), 0.72),
}


def _index_l1_components(
    component_nodes: Iterable[Mapping[str, Any]],
) -> dict[str, str]:
    """Map uppercase ``l1_category`` -> representative ``component_id`` (preferring L1-only nodes)."""
    l1_only: dict[str, str] = {}
    l1_fallback: dict[str, str] = {}

    for node in component_nodes:
        comp_id = (node.get("component_id") or "").strip()
        l1 = (node.get("l1_category") or "").strip().upper()
        l2 = node.get("l2_subcategory")
        if not comp_id or not l1 or comp_id in _UNKNOWN_COMPONENT_IDS:
            continue
        if l2 is None:
            l1_only.setdefault(l1, comp_id)
        else:
            l1_fallback.setdefault(l1, comp_id)

    merged = dict(l1_fallback)
    merged.update(l1_only)
    return merged


def build_dtc_component_edges(
    dtc_records: Iterable[Mapping[str, Any]],
    component_nodes: Iterable[Mapping[str, Any]],
    *,
    max_edges_per_dtc: int = 3,
) -> list[dict[str, Any]]:
    """Build ``edges_dtc_component`` (**G7**) via OBDex keywords + SAE J2012 taxonomy.

    Every emitted edge references an existing ``component_id`` from ``component_nodes``
    and includes ``mapping_method`` (``"keyword"`` or ``"sae_taxonomy"``) and
    ``confidence`` in ``(0.0, 1.0]``.
    """
    l1_index = _index_l1_components(component_nodes)
    if not l1_index:
        return []

    edges: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    for rec in dtc_records:
        raw_code = (rec.get("code") or "").strip().upper()
        if not raw_code or raw_code in seen_codes:
            continue
        seen_codes.add(raw_code)

        # comp_id -> (confidence, mapping_method)
        matches: dict[str, tuple[float, str]] = {}

        # 1. Keyword matching over OBDex affected_components[]
        affected_raw = rec.get("affected_components") or []
        affected_upper = " | ".join(
            str(item).strip().upper() for item in affected_raw if item and str(item).strip()
        )
        if affected_upper:
            for keywords, candidate_l1s, conf in _KEYWORD_TO_NHTSA_L1:
                if any(kw in affected_upper for kw in keywords):
                    for l1 in candidate_l1s:
                        if comp_id := l1_index.get(l1):
                            prev = matches.get(comp_id)
                            if prev is None or conf > prev[0]:
                                matches[comp_id] = (conf, "keyword")
                            break  # Take top existing canonical NHTSA L1 for this keyword group

        # 2. Deterministic SAE J2012 taxonomy derivation (fallback / baseline)
        tax = derive_dtc_taxonomy(raw_code)
        if tax is not None:
            cand_l1s, sae_conf = _SAE_SUBSYSTEM_TO_NHTSA_L1.get(
                tax.subsystem, (("ELECTRICAL SYSTEM",), 0.60)
            )
            for l1 in cand_l1s:
                if comp_id := l1_index.get(l1):
                    prev = matches.get(comp_id)
                    if prev is None:
                        matches[comp_id] = (sae_conf, "sae_taxonomy")
                    break  # Keep crisp 1-hop taxonomy anchor

        # Sort by confidence desc, keyword before sae_taxonomy, then component_id asc
        ranked = sorted(
            matches.items(),
            key=lambda kv: (-kv[1][0], 0 if kv[1][1] == "keyword" else 1, kv[0]),
        )[:max_edges_per_dtc]

        for comp_id, (conf, method) in ranked:
            edges.append(
                {
                    "code": raw_code,
                    "component_id": comp_id,
                    "mapping_method": method,
                    "confidence": round(conf, 2),
                }
            )

    edges.sort(key=lambda e: (e["code"], e["component_id"]))
    return edges


# ---------------------------------------------------------------------------
# G10: Referential Integrity Gate & AuraDB Free-Tier Cap Gate
# ---------------------------------------------------------------------------


def validate_graph_referential_integrity(
    nodes: Mapping[str, list[dict[str, Any]]],
    edges: Mapping[str, list[dict[str, Any]]],
    *,
    max_nodes: int = AURADB_MAX_NODES,
    max_relationships: int = AURADB_MAX_RELATIONSHIPS,
) -> dict[str, Any]:
    """Validate **G10** (0 dangling FKs, 0 duplicate PKs) and AuraDB Free-Tier caps.

    Returns a structured gate report suitable for assertions and
    ``graph_build_summary.json``.
    """
    missing_node_tables = sorted(set(NODE_TABLE_SCHEMAS) - set(nodes))
    missing_edge_tables = sorted(set(EDGE_TABLE_SCHEMAS) - set(edges))

    pk_sets: dict[str, set[str]] = {}
    duplicate_pks: dict[str, int] = {}
    total_nodes = 0

    for table_name, pk_col in NODE_PRIMARY_KEYS.items():
        rows = nodes.get(table_name, [])
        total_nodes += len(rows)
        seen: set[str] = set()
        dups = 0
        for row in rows:
            val = row.get(pk_col)
            if val is None or val in seen:
                dups += 1
            else:
                seen.add(str(val))
        pk_sets[table_name] = seen
        if dups > 0:
            duplicate_pks[table_name] = dups

    dangling_edges: dict[str, dict[str, Any]] = {}
    total_relationships = 0

    for edge_table, ((src_col, src_node_table), (dst_col, dst_node_table)) in EDGE_FOREIGN_KEYS.items():
        rows = edges.get(edge_table, [])
        total_relationships += len(rows)
        src_pks = pk_sets.get(src_node_table, set())
        dst_pks = pk_sets.get(dst_node_table, set())

        src_missing: list[str] = []
        dst_missing: list[str] = []
        src_missing_count = 0
        dst_missing_count = 0

        for row in rows:
            s_val = row.get(src_col)
            if s_val is None or str(s_val) not in src_pks:
                src_missing_count += 1
                if len(src_missing) < 5:
                    src_missing.append(str(s_val))
            d_val = row.get(dst_col)
            if d_val is None or str(d_val) not in dst_pks:
                dst_missing_count += 1
                if len(dst_missing) < 5:
                    dst_missing.append(str(d_val))

        if src_missing_count > 0 or dst_missing_count > 0:
            dangling_edges[edge_table] = {
                f"missing_{src_col}": src_missing_count,
                f"sample_missing_{src_col}": src_missing,
                f"missing_{dst_col}": dst_missing_count,
                f"sample_missing_{dst_col}": dst_missing,
            }

    referential_integrity_passed = (
        not missing_node_tables
        and not missing_edge_tables
        and not duplicate_pks
        and not dangling_edges
    )
    within_node_cap = total_nodes <= max_nodes
    within_rel_cap = total_relationships <= max_relationships

    return {
        "referential_integrity_passed": referential_integrity_passed,
        "missing_node_tables": missing_node_tables,
        "missing_edge_tables": missing_edge_tables,
        "duplicate_pks": duplicate_pks,
        "dangling_edges": dangling_edges,
        "total_nodes": total_nodes,
        "auradb_max_nodes": max_nodes,
        "within_auradb_node_cap": within_node_cap,
        "total_relationships": total_relationships,
        "auradb_max_relationships": max_relationships,
        "within_auradb_relationship_cap": within_rel_cap,
        "all_gates_passed": (
            referential_integrity_passed and within_node_cap and within_rel_cap
        ),
    }
