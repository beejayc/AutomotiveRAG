"""PyArrow schemas, table registry, and AuraDB Free-Tier caps for Gold Knowledge Graph.

Matches the 7 node tables and 11 edge tables defined in ``designdocs/schema.md``
(Sections 2.2, 3.2, and 4) for Neo4j AuraDB Free ingestion.
"""

from __future__ import annotations

import pyarrow as pa

# ---------------------------------------------------------------------------
# Neo4j AuraDB Free-Tier Limits
# ---------------------------------------------------------------------------

AURADB_MAX_NODES: int = 200_000
AURADB_MAX_RELATIONSHIPS: int = 400_000

# ---------------------------------------------------------------------------
# 7 Node Table PyArrow Schemas
# ---------------------------------------------------------------------------

NODES_MANUFACTURER_SCHEMA = pa.schema(
    [
        pa.field("mfr_id", pa.string(), nullable=False),
        pa.field("name_canonical", pa.string(), nullable=False),
        pa.field("raw_aliases", pa.list_(pa.string()), nullable=False),
    ]
)

NODES_VEHICLE_SCHEMA = pa.schema(
    [
        pa.field("vehicle_key", pa.string(), nullable=False),
        pa.field("make", pa.string(), nullable=False),
        pa.field("model", pa.string(), nullable=False),
        pa.field("year", pa.int32(), nullable=False),
        pa.field("vclasses", pa.list_(pa.string()), nullable=False),
        pa.field("fuel_types", pa.list_(pa.string()), nullable=False),
        pa.field("drive_types", pa.list_(pa.string()), nullable=False),
        pa.field("powertrain_signatures", pa.list_(pa.string()), nullable=False),
        pa.field("mpg_comb_min", pa.int32(), nullable=True),
        pa.field("mpg_comb_max", pa.int32(), nullable=True),
        pa.field("is_ev_available", pa.bool_(), nullable=False),
    ]
)

NODES_COMPONENT_SCHEMA = pa.schema(
    [
        pa.field("component_id", pa.string(), nullable=False),
        pa.field("name_canonical", pa.string(), nullable=False),
        pa.field("l1_category", pa.string(), nullable=False),
        pa.field("l2_subcategory", pa.string(), nullable=True),
    ]
)

NODES_RECALL_SCHEMA = pa.schema(
    [
        pa.field("campaign_id", pa.string(), nullable=False),
        pa.field("campaign_id_9", pa.string(), nullable=False),
        pa.field("mfg_camp_no", pa.string(), nullable=True),
        pa.field("report_date", pa.string(), nullable=True),
        pa.field("units_affected", pa.int64(), nullable=True),
        pa.field("influenced_by", pa.string(), nullable=True),
        pa.field("do_not_drive", pa.bool_(), nullable=False),
        pa.field("park_outside", pa.bool_(), nullable=False),
        pa.field("completion_rate_pct", pa.float64(), nullable=True),
        pa.field("recall_link", pa.string(), nullable=True),
        pa.field("subject", pa.string(), nullable=True),
        pa.field("defect_summary", pa.string(), nullable=True),
        pa.field("consequence", pa.string(), nullable=True),
        pa.field("remedy", pa.string(), nullable=True),
        pa.field("mfr_part_numbers", pa.list_(pa.string()), nullable=False),
    ]
)

NODES_INVESTIGATION_SCHEMA = pa.schema(
    [
        pa.field("action_number", pa.string(), nullable=False),
        pa.field("inv_type", pa.string(), nullable=False),
        pa.field("status", pa.string(), nullable=False),
        pa.field("open_date", pa.string(), nullable=True),
        pa.field("close_date", pa.string(), nullable=True),
        pa.field("subject", pa.string(), nullable=True),
        pa.field("summary", pa.string(), nullable=True),
    ]
)

NODES_TSB_SCHEMA = pa.schema(
    [
        pa.field("nhtsa_id", pa.string(), nullable=False),
        pa.field("tsb_doc_id", pa.string(), nullable=True),
        pa.field("comm_type", pa.string(), nullable=True),
        pa.field("date_added", pa.string(), nullable=True),
        pa.field("mfr_comm_date", pa.string(), nullable=True),
        pa.field("mfr_campaign_sw_id", pa.string(), nullable=True),
        pa.field("pdf_url", pa.string(), nullable=True),
        pa.field("summary_short", pa.string(), nullable=True),
    ]
)

NODES_DTC_SCHEMA = pa.schema(
    [
        pa.field("code", pa.string(), nullable=False),
        pa.field("title", pa.string(), nullable=True),
        pa.field("description", pa.string(), nullable=True),
        pa.field("system", pa.string(), nullable=False),
        pa.field("scope", pa.string(), nullable=False),
        pa.field("subsystem", pa.string(), nullable=False),
        pa.field("affected_components", pa.list_(pa.string()), nullable=False),
        pa.field("symptoms", pa.list_(pa.string()), nullable=False),
    ]
)

# ---------------------------------------------------------------------------
# 11 Edge Table PyArrow Schemas
# ---------------------------------------------------------------------------

EDGES_MFR_VEHICLE_SCHEMA = pa.schema(
    [
        pa.field("mfr_id", pa.string(), nullable=False),
        pa.field("vehicle_key", pa.string(), nullable=False),
    ]
)

EDGES_VEHICLE_POWERTRAIN_SCHEMA = pa.schema(
    [
        pa.field("vehicle_a", pa.string(), nullable=False),
        pa.field("vehicle_b", pa.string(), nullable=False),
        pa.field("shared_signature", pa.string(), nullable=False),
        pa.field("powertrain_kind", pa.string(), nullable=False),
    ]
)

EDGES_VEHICLE_DEFECT_STATS_SCHEMA = pa.schema(
    [
        pa.field("vehicle_key", pa.string(), nullable=False),
        pa.field("component_id", pa.string(), nullable=False),
        pa.field("complaint_count", pa.int32(), nullable=False),
        pa.field("crash_count", pa.int32(), nullable=False),
        pa.field("fire_count", pa.int32(), nullable=False),
        pa.field("injury_count", pa.int32(), nullable=False),
        pa.field("death_count", pa.int32(), nullable=False),
        pa.field("towed_count", pa.int32(), nullable=False),
        pa.field("medical_attn_count", pa.int32(), nullable=False),
        pa.field("avg_mileage_valid", pa.float64(), nullable=True),
        pa.field("latest_complaint_date", pa.int32(), nullable=True),
    ]
)

EDGES_RECALL_VEHICLE_SCHEMA = pa.schema(
    [
        pa.field("campaign_id", pa.string(), nullable=False),
        pa.field("vehicle_key", pa.string(), nullable=False),
    ]
)

EDGES_RECALL_COMPONENT_SCHEMA = pa.schema(
    [
        pa.field("campaign_id", pa.string(), nullable=False),
        pa.field("component_id", pa.string(), nullable=False),
    ]
)

EDGES_INV_VEHICLE_SCHEMA = pa.schema(
    [
        pa.field("action_number", pa.string(), nullable=False),
        pa.field("vehicle_key", pa.string(), nullable=False),
    ]
)

EDGES_INV_COMPONENT_SCHEMA = pa.schema(
    [
        pa.field("action_number", pa.string(), nullable=False),
        pa.field("component_id", pa.string(), nullable=False),
    ]
)

EDGES_INV_RECALL_SCHEMA = pa.schema(
    [
        pa.field("action_number", pa.string(), nullable=False),
        pa.field("campaign_id", pa.string(), nullable=False),
    ]
)

EDGES_TSB_VEHICLE_SCHEMA = pa.schema(
    [
        pa.field("nhtsa_id", pa.string(), nullable=False),
        pa.field("vehicle_key", pa.string(), nullable=False),
    ]
)

EDGES_TSB_COMPONENT_SCHEMA = pa.schema(
    [
        pa.field("nhtsa_id", pa.string(), nullable=False),
        pa.field("component_id", pa.string(), nullable=False),
    ]
)

EDGES_DTC_COMPONENT_SCHEMA = pa.schema(
    [
        pa.field("code", pa.string(), nullable=False),
        pa.field("component_id", pa.string(), nullable=False),
        pa.field("mapping_method", pa.string(), nullable=False),
        pa.field("confidence", pa.float64(), nullable=False),
    ]
)

# ---------------------------------------------------------------------------
# Table Registries & Referential Integrity Metadata
# ---------------------------------------------------------------------------

NODE_TABLE_SCHEMAS: dict[str, pa.Schema] = {
    "nodes_manufacturer": NODES_MANUFACTURER_SCHEMA,
    "nodes_vehicle": NODES_VEHICLE_SCHEMA,
    "nodes_component": NODES_COMPONENT_SCHEMA,
    "nodes_recall": NODES_RECALL_SCHEMA,
    "nodes_investigation": NODES_INVESTIGATION_SCHEMA,
    "nodes_tsb": NODES_TSB_SCHEMA,
    "nodes_dtc": NODES_DTC_SCHEMA,
}

EDGE_TABLE_SCHEMAS: dict[str, pa.Schema] = {
    "edges_mfr_vehicle": EDGES_MFR_VEHICLE_SCHEMA,
    "edges_vehicle_powertrain": EDGES_VEHICLE_POWERTRAIN_SCHEMA,
    "edges_vehicle_defect_stats": EDGES_VEHICLE_DEFECT_STATS_SCHEMA,
    "edges_recall_vehicle": EDGES_RECALL_VEHICLE_SCHEMA,
    "edges_recall_component": EDGES_RECALL_COMPONENT_SCHEMA,
    "edges_inv_vehicle": EDGES_INV_VEHICLE_SCHEMA,
    "edges_inv_component": EDGES_INV_COMPONENT_SCHEMA,
    "edges_inv_recall": EDGES_INV_RECALL_SCHEMA,
    "edges_tsb_vehicle": EDGES_TSB_VEHICLE_SCHEMA,
    "edges_tsb_component": EDGES_TSB_COMPONENT_SCHEMA,
    "edges_dtc_component": EDGES_DTC_COMPONENT_SCHEMA,
}

ALL_GRAPH_TABLE_SCHEMAS: dict[str, pa.Schema] = {
    **NODE_TABLE_SCHEMAS,
    **EDGE_TABLE_SCHEMAS,
}

NODE_PRIMARY_KEYS: dict[str, str] = {
    "nodes_manufacturer": "mfr_id",
    "nodes_vehicle": "vehicle_key",
    "nodes_component": "component_id",
    "nodes_recall": "campaign_id",
    "nodes_investigation": "action_number",
    "nodes_tsb": "nhtsa_id",
    "nodes_dtc": "code",
}

# Maps each edge table to ((src_col, src_node_table), (dst_col, dst_node_table))
EDGE_FOREIGN_KEYS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "edges_mfr_vehicle": (("mfr_id", "nodes_manufacturer"), ("vehicle_key", "nodes_vehicle")),
    "edges_vehicle_powertrain": (("vehicle_a", "nodes_vehicle"), ("vehicle_b", "nodes_vehicle")),
    "edges_vehicle_defect_stats": (("vehicle_key", "nodes_vehicle"), ("component_id", "nodes_component")),
    "edges_recall_vehicle": (("campaign_id", "nodes_recall"), ("vehicle_key", "nodes_vehicle")),
    "edges_recall_component": (("campaign_id", "nodes_recall"), ("component_id", "nodes_component")),
    "edges_inv_vehicle": (("action_number", "nodes_investigation"), ("vehicle_key", "nodes_vehicle")),
    "edges_inv_component": (("action_number", "nodes_investigation"), ("component_id", "nodes_component")),
    "edges_inv_recall": (("action_number", "nodes_investigation"), ("campaign_id", "nodes_recall")),
    "edges_tsb_vehicle": (("nhtsa_id", "nodes_tsb"), ("vehicle_key", "nodes_vehicle")),
    "edges_tsb_component": (("nhtsa_id", "nodes_tsb"), ("component_id", "nodes_component")),
    "edges_dtc_component": (("code", "nodes_dtc"), ("component_id", "nodes_component")),
}
