"""Sprint 8: Gold Knowledge Graph Builder & Referential Integrity Gate.

Materializes all 7 node tables and 11 edge tables defined in
``designdocs/schema.md`` (Sections 2.2 & 3.2) as ZSTD-compressed Parquet files
under ``data/gold/graph/``, plus ``graph_build_summary.json``.

Reuses existing Bronze/Silver parsers (``ingestion.parsers``), canonicalizers
(``ingestion.canonicalizer``), and fan-in deduplicators (``ingestion.dedup``)
without duplicating parsing logic.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ingestion.build_qdrant_gold import _load_dot_recall_enrichment
from ingestion.canonicalizer import (
    canonicalize_component,
    canonicalize_make,
    derive_dtc_taxonomy,
)
from ingestion.config import (
    DEFAULT_RAWDATA_DIR,
    PROJECT_ROOT,
    TARGET_OEMS,
)
from ingestion.dedup import (
    deduplicate_complaints,
    deduplicate_investigations,
    deduplicate_recalls,
    deduplicate_tsbs,
)
from ingestion.graph_joins import (
    build_dtc_component_edges,
    build_inv_recall_edges,
    build_manufacturer_nodes,
    build_powertrain_edges,
    build_vehicle_defect_stats_edges,
    build_vehicle_nodes_from_epa_and_nhtsa,
    validate_graph_referential_integrity,
)
from ingestion.graph_schema import (
    ALL_GRAPH_TABLE_SCHEMAS,
    EDGE_TABLE_SCHEMAS,
    NODE_TABLE_SCHEMAS,
)
from ingestion.parsers import (
    parse_complaints,
    parse_epa_vehicles,
    parse_investigations,
    parse_obdex_dtcs,
    parse_recalls,
    parse_tsbs,
    write_records_parquet,
)
from ingestion.text_cleaning import clean_and_redact_text

DEFAULT_GRAPH_GOLD_DIR = PROJECT_ROOT / "data" / "gold" / "graph"
_TSB_SUMMARY_MAX_CHARS = 600


def _truncate_text(text: str | None, max_chars: int = _TSB_SUMMARY_MAX_CHARS) -> str | None:
    if not text:
        return None
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3].rstrip() + "..."


def _register_components(
    raw_components: Iterable[str | None],
    registry: dict[str, dict[str, Any]],
    *,
    skip_unknown: bool = False,
) -> None:
    """Register canonicalized NHTSA components into ``registry`` keyed by ``component_id``."""
    for raw in raw_components:
        comp = canonicalize_component(raw)
        if comp is None:
            continue
        if skip_unknown and comp.is_unknown:
            continue
        if comp.component_id not in registry:
            registry[comp.component_id] = {
                "component_id": comp.component_id,
                "name_canonical": comp.name_canonical,
                "l1_category": comp.l1,
                "l2_subcategory": comp.l2,
            }


def _collect_raw_make_aliases(
    rows: Iterable[dict[str, Any]],
    aliases_by_make: dict[str, set[str]],
    *,
    make_field: str = "make_raw",
    mfg_field: str | None = None,
) -> None:
    for row in rows:
        raw_make = row.get(make_field)
        canonical = canonicalize_make(raw_make)
        if not canonical:
            continue
        if raw_make:
            aliases_by_make[canonical].add(str(raw_make).strip().upper())
        if mfg_field and (raw_mfg := row.get(mfg_field)):
            aliases_by_make[canonical].add(str(raw_mfg).strip().upper())


def _explode_entity_edges(
    records: Iterable[dict[str, Any]],
    *,
    id_field: str,
    target_list_field: str,
    target_col: str,
    valid_targets: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Explode a deduplicated entity's list field into deduplicated edge rows."""
    pairs: set[tuple[str, str]] = set()
    for rec in records:
        src_id = rec.get(id_field)
        if not src_id:
            continue
        for tgt in rec.get(target_list_field) or []:
            if not tgt:
                continue
            if valid_targets is not None and tgt not in valid_targets:
                continue
            pairs.add((str(src_id), str(tgt)))
    return [
        {id_field: src, target_col: tgt}
        for src, tgt in sorted(pairs)
    ]


def build_graph_gold_artifacts(
    *,
    rawdata_dir: Path = DEFAULT_RAWDATA_DIR,
    output_dir: Path = DEFAULT_GRAPH_GOLD_DIR,
    enforce_gates: bool = True,
) -> dict[str, Any]:
    """Build all 18 Gold Knowledge Graph Parquet tables and quality-gate summary."""
    t0 = time.perf_counter()
    rawdata_dir = Path(rawdata_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    component_registry: dict[str, dict[str, Any]] = {}
    aliases_by_make: dict[str, set[str]] = defaultdict(set)
    nhtsa_vehicle_keys: set[str] = set()

    # 1. Recalls (+ DOT CSV enrichment)
    print("[1/7] Parsing & deduplicating Recalls...", flush=True)
    dot_enrich = _load_dot_recall_enrichment(
        rawdata_dir / "recalls" / "dot_recalls_6axg_epim.csv"
    )
    rcl_path = rawdata_dir / "recalls" / "FLAT_RCL_POST_2010.zip"
    rcl_rows: list[dict[str, Any]] = []
    if rcl_path.is_file():
        rcl_rows, _ = parse_recalls(rcl_path, apply_scope_filter=True)
    _register_components((r.get("comp_name") for r in rcl_rows), component_registry)
    _collect_raw_make_aliases(rcl_rows, aliases_by_make, mfg_field="mfg_name")
    rcl_dedup, _ = deduplicate_recalls(rcl_rows)

    nodes_recall: list[dict[str, Any]] = []
    for rec in rcl_dedup:
        nhtsa_vehicle_keys.update(rec["affected_vehicle_keys"])
        extra = dot_enrich.get(rec["campaign_id"], {})
        mfg_camp_nos = rec.get("mfg_campaign_numbers") or []
        nodes_recall.append(
            {
                "campaign_id": rec["campaign_id"],
                "campaign_id_9": rec["campaign_id_9"],
                "mfg_camp_no": mfg_camp_nos[0] if mfg_camp_nos else None,
                "report_date": rec.get("report_date_iso"),
                "units_affected": rec.get("units_affected"),
                "influenced_by": rec.get("influenced_by"),
                "do_not_drive": bool(rec.get("do_not_drive")),
                "park_outside": bool(rec.get("park_outside")),
                "completion_rate_pct": extra.get("completion_rate_pct"),
                "recall_link": extra.get("recall_link"),
                "subject": extra.get("subject"),
                "defect_summary": rec.get("desc_defect"),
                "consequence": rec.get("consequence_defect"),
                "remedy": rec.get("corrective_action"),
                "mfr_part_numbers": list(rec.get("mfr_part_numbers") or []),
            }
        )
    print(f"      -> {len(nodes_recall):,} recall nodes", flush=True)

    # 2. Complaints (2020-2026) -> deduplicate -> aggregated defect stats (G2)
    print("[2/7] Parsing & deduplicating Complaints (2020-2026) for G2 Defect Stats...", flush=True)
    cmpl_files = [
        rawdata_dir / "complaints" / "COMPLAINTS_RECEIVED_2020-2024.zip",
        rawdata_dir / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip",
    ]
    all_cmpl_rows: list[dict[str, Any]] = []
    for fpath in cmpl_files:
        if fpath.is_file():
            rows, _ = parse_complaints(fpath, apply_scope_filter=True)
            all_cmpl_rows.extend(rows)
    _register_components(
        (r.get("comp_desc") for r in all_cmpl_rows),
        component_registry,
        skip_unknown=True,
    )
    _collect_raw_make_aliases(all_cmpl_rows, aliases_by_make, mfg_field="mfr_name")
    cmpl_dedup, _ = deduplicate_complaints(all_cmpl_rows)
    for rec in cmpl_dedup:
        if vkey := rec.get("vehicle_key"):
            nhtsa_vehicle_keys.add(vkey)
    print(f"      -> {len(cmpl_dedup):,} deduplicated complaint ODINOs", flush=True)

    # 3. TSBs (2015-2026)
    print("[3/7] Parsing & deduplicating TSBs (2015-2026)...", flush=True)
    tsb_files = [
        rawdata_dir / "tsbs" / "TSBS_RECEIVED_2015-2019.zip",
        rawdata_dir / "tsbs" / "TSBS_RECEIVED_2020-2024.zip",
        rawdata_dir / "tsbs" / "TSBS_RECEIVED_2025-2026.zip",
    ]
    all_tsb_rows: list[dict[str, Any]] = []
    for fpath in tsb_files:
        if fpath.is_file():
            rows, _ = parse_tsbs(fpath, apply_scope_filter=True)
            all_tsb_rows.extend(rows)
    _register_components((r.get("comp_name") for r in all_tsb_rows), component_registry)
    _collect_raw_make_aliases(all_tsb_rows, aliases_by_make)
    tsb_dedup, _ = deduplicate_tsbs(all_tsb_rows)

    nodes_tsb: list[dict[str, Any]] = []
    for rec in tsb_dedup:
        nhtsa_vehicle_keys.update(rec["affected_vehicle_keys"])
        summary_clean = rec.get("summary")
        if summary_clean:
            summary_clean, _, _, _ = clean_and_redact_text(
                summary_clean, apply_smart_casing=True, apply_pii_redaction=False
            )
        nodes_tsb.append(
            {
                "nhtsa_id": rec["nhtsa_id"],
                "tsb_doc_id": rec.get("tsb_doc_id"),
                "comm_type": rec.get("comm_type"),
                "date_added": rec.get("date_added_iso"),
                "mfr_comm_date": rec.get("mfr_comm_date_iso"),
                "mfr_campaign_sw_id": rec.get("mfr_campaign_sw_id"),
                "pdf_url": rec.get("pdf_url"),
                "summary_short": _truncate_text(summary_clean),
            }
        )
    print(f"      -> {len(nodes_tsb):,} TSB nodes", flush=True)

    # 4. Investigations (FLAT_INV.zip)
    print("[4/7] Parsing & deduplicating Investigations...", flush=True)
    inv_path = rawdata_dir / "investigations" / "FLAT_INV.zip"
    inv_rows: list[dict[str, Any]] = []
    if inv_path.is_file():
        inv_rows, _ = parse_investigations(inv_path, apply_scope_filter=True)
    _register_components((r.get("comp_name") for r in inv_rows), component_registry)
    _collect_raw_make_aliases(inv_rows, aliases_by_make, mfg_field="mfr_name")
    inv_dedup, _ = deduplicate_investigations(inv_rows)

    nodes_investigation: list[dict[str, Any]] = []
    for rec in inv_dedup:
        nhtsa_vehicle_keys.update(rec["affected_vehicle_keys"])
        summary_clean = rec.get("summary")
        if summary_clean:
            summary_clean, _, _, _ = clean_and_redact_text(
                summary_clean, apply_smart_casing=True, apply_pii_redaction=False
            )
        nodes_investigation.append(
            {
                "action_number": rec["action_number"],
                "inv_type": rec["inv_type"],
                "status": rec["status"],
                "open_date": rec.get("open_date_iso"),
                "close_date": rec.get("close_date_iso"),
                "subject": rec.get("subject"),
                "summary": summary_clean,
            }
        )
    print(f"      -> {len(nodes_investigation):,} investigation nodes", flush=True)

    # 5. EPA Vehicles (vehicles.csv.zip) -> B7 vehicle nodes + G8a/G8b powertrain edges
    print("[5/7] Parsing EPA Vehicles & building Vehicle/Manufacturer nodes + Powertrain edges...", flush=True)
    epa_path = rawdata_dir / "epa" / "vehicles.csv.zip"
    epa_rows: list[dict[str, Any]] = []
    if epa_path.is_file():
        epa_rows, _ = parse_epa_vehicles(epa_path, apply_scope_filter=True)
    _collect_raw_make_aliases(epa_rows, aliases_by_make)

    nodes_vehicle = build_vehicle_nodes_from_epa_and_nhtsa(epa_rows, nhtsa_vehicle_keys)
    valid_vehicle_keys = {v["vehicle_key"] for v in nodes_vehicle}

    all_makes = set(TARGET_OEMS) | {v["make"] for v in nodes_vehicle}
    nodes_manufacturer = build_manufacturer_nodes(
        all_makes, raw_aliases_by_make=aliases_by_make
    )
    nodes_component = [
        component_registry[cid] for cid in sorted(component_registry)
    ]
    valid_component_ids = set(component_registry.keys())

    # 6. OBDex DTCs -> nodes_dtc + G7 edges_dtc_component
    print("[6/7] Parsing OBDex DTCs & building all 11 Edge tables...", flush=True)
    dtc_path = rawdata_dir / "dtc" / "obdex_generic.min.json"
    dtc_rows: list[dict[str, Any]] = []
    if dtc_path.is_file():
        dtc_rows, _ = parse_obdex_dtcs(dtc_path)

    nodes_dtc_map: dict[str, dict[str, Any]] = {}
    for rec in dtc_rows:
        code = (rec.get("code") or "").strip().upper()
        if not code or code in nodes_dtc_map:
            continue
        tax = derive_dtc_taxonomy(code)
        nodes_dtc_map[code] = {
            "code": code,
            "title": rec.get("title_en"),
            "description": rec.get("description_en"),
            "system": tax.system if tax else "Unknown",
            "scope": tax.scope if tax else "Generic",
            "subsystem": tax.subsystem if tax else "Other",
            "affected_components": [
                str(x).strip()
                for x in (rec.get("affected_components") or [])
                if x and str(x).strip()
            ],
            "symptoms": [
                str(x).strip()
                for x in (rec.get("symptoms") or [])
                if x and str(x).strip()
            ],
        }
    nodes_dtc = [nodes_dtc_map[c] for c in sorted(nodes_dtc_map)]

    # Build all 11 edge tables
    edges_mfr_vehicle = sorted(
        (
            {"mfr_id": v["make"], "vehicle_key": v["vehicle_key"]}
            for v in nodes_vehicle
        ),
        key=lambda e: (e["mfr_id"], e["vehicle_key"]),
    )
    edges_vehicle_powertrain = build_powertrain_edges(
        epa_rows, valid_vehicle_keys=valid_vehicle_keys
    )
    edges_vehicle_defect_stats = build_vehicle_defect_stats_edges(
        cmpl_dedup,
        valid_vehicle_keys=valid_vehicle_keys,
        valid_component_ids=valid_component_ids,
    )
    edges_recall_vehicle = _explode_entity_edges(
        rcl_dedup,
        id_field="campaign_id",
        target_list_field="affected_vehicle_keys",
        target_col="vehicle_key",
        valid_targets=valid_vehicle_keys,
    )
    edges_recall_component = _explode_entity_edges(
        rcl_dedup,
        id_field="campaign_id",
        target_list_field="component_ids",
        target_col="component_id",
        valid_targets=valid_component_ids,
    )
    edges_inv_vehicle = _explode_entity_edges(
        inv_dedup,
        id_field="action_number",
        target_list_field="affected_vehicle_keys",
        target_col="vehicle_key",
        valid_targets=valid_vehicle_keys,
    )
    edges_inv_component = _explode_entity_edges(
        inv_dedup,
        id_field="action_number",
        target_list_field="component_ids",
        target_col="component_id",
        valid_targets=valid_component_ids,
    )
    recall_id_set = {r["campaign_id"] for r in nodes_recall}
    edges_inv_recall = build_inv_recall_edges(inv_dedup, recall_id_set)
    edges_tsb_vehicle = _explode_entity_edges(
        tsb_dedup,
        id_field="nhtsa_id",
        target_list_field="affected_vehicle_keys",
        target_col="vehicle_key",
        valid_targets=valid_vehicle_keys,
    )
    edges_tsb_component = _explode_entity_edges(
        tsb_dedup,
        id_field="nhtsa_id",
        target_list_field="component_ids",
        target_col="component_id",
        valid_targets=valid_component_ids,
    )
    edges_dtc_component = build_dtc_component_edges(dtc_rows, nodes_component)

    node_tables: dict[str, list[dict[str, Any]]] = {
        "nodes_manufacturer": nodes_manufacturer,
        "nodes_vehicle": nodes_vehicle,
        "nodes_component": nodes_component,
        "nodes_recall": nodes_recall,
        "nodes_investigation": nodes_investigation,
        "nodes_tsb": nodes_tsb,
        "nodes_dtc": nodes_dtc,
    }
    edge_tables: dict[str, list[dict[str, Any]]] = {
        "edges_mfr_vehicle": edges_mfr_vehicle,
        "edges_vehicle_powertrain": edges_vehicle_powertrain,
        "edges_vehicle_defect_stats": edges_vehicle_defect_stats,
        "edges_recall_vehicle": edges_recall_vehicle,
        "edges_recall_component": edges_recall_component,
        "edges_inv_vehicle": edges_inv_vehicle,
        "edges_inv_component": edges_inv_component,
        "edges_inv_recall": edges_inv_recall,
        "edges_tsb_vehicle": edges_tsb_vehicle,
        "edges_tsb_component": edges_tsb_component,
        "edges_dtc_component": edges_dtc_component,
    }

    # 7. G10 Referential Integrity & AuraDB Free-Tier Cap Gate + Parquet Write
    print("[7/7] Running G10 Referential Integrity Gate & writing 18 Parquet tables...", flush=True)
    quality_gates = validate_graph_referential_integrity(node_tables, edge_tables)
    if enforce_gates and not quality_gates["all_gates_passed"]:
        raise RuntimeError(
            f"Graph Gold Quality Gate FAILED: {json.dumps(quality_gates, indent=2)}"
        )

    artifacts: dict[str, dict[str, Any]] = {}
    all_tables = {**node_tables, **edge_tables}
    for table_name, schema in ALL_GRAPH_TABLE_SCHEMAS.items():
        rows = all_tables[table_name]
        out_path = write_records_parquet(
            rows, output_dir / f"{table_name}.parquet", schema=schema
        )
        artifacts[table_name] = {
            "path": str(out_path),
            "rows": len(rows),
            "bytes": out_path.stat().st_size,
        }

    # Compute rich diagnostic stats for graph_build_summary.json
    inv_with_camp = sum(1 for inv in inv_dedup if inv.get("linked_campaign_ids"))
    unique_inv_matched = len({e["action_number"] for e in edges_inv_recall})
    inv_join_rate = (
        round((unique_inv_matched / inv_with_camp) * 100.0, 2)
        if inv_with_camp > 0
        else 0.0
    )

    pt_counts = Counter(e["powertrain_kind"] for e in edges_vehicle_powertrain)
    dtc_method_counts = Counter(e["mapping_method"] for e in edges_dtc_component)

    elapsed = round(time.perf_counter() - t0, 2)
    summary: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_seconds": elapsed,
        "node_counts": {k: len(node_tables[k]) for k in NODE_TABLE_SCHEMAS},
        "total_nodes": quality_gates["total_nodes"],
        "edge_counts": {k: len(edge_tables[k]) for k in EDGE_TABLE_SCHEMAS},
        "total_relationships": quality_gates["total_relationships"],
        "inv_recall_join_stats": {
            "investigations_with_linked_campno": inv_with_camp,
            "unique_investigations_matched": unique_inv_matched,
            "matched_edges": len(edges_inv_recall),
            "join_rate_pct": inv_join_rate,
        },
        "powertrain_edge_breakdown": {
            "ice_hybrid": pt_counts.get("ice_hybrid", 0),
            "ev": pt_counts.get("ev", 0),
            "total": len(edges_vehicle_powertrain),
        },
        "dtc_component_breakdown": {
            "keyword": dtc_method_counts.get("keyword", 0),
            "sae_taxonomy": dtc_method_counts.get("sae_taxonomy", 0),
            "total": len(edges_dtc_component),
        },
        "quality_gates": quality_gates,
        "artifacts": artifacts,
    }

    summary_path = output_dir / "graph_build_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"DONE in {elapsed}s: {quality_gates['total_nodes']:,} nodes, "
        f"{quality_gates['total_relationships']:,} edges written to {output_dir} "
        f"(G10 RI passed={quality_gates['referential_integrity_passed']})",
        flush=True,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build Sprint 8 Gold Knowledge Graph Parquet artifacts."
    )
    parser.add_argument("--rawdata-dir", type=Path, default=DEFAULT_RAWDATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_GRAPH_GOLD_DIR)
    args = parser.parse_args()

    build_graph_gold_artifacts(
        rawdata_dir=args.rawdata_dir,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    main()
