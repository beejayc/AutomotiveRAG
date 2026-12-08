"""Neo4j AuraDB DDL constraints, indexes, and idempotent UNWIND/MERGE loader specs.

Implements the Neo4j schema from ``designdocs/schema.md`` (Sections 2.2, 3.2 & 4):
- 7 ``UNIQUE`` constraints (one per canonical node label)
- 4 secondary lookup indexes for common automotive safety predicates
- 7 declarative node load specs + 11 declarative edge load specs using
  parameterized ``UNWIND $rows AS row MERGE ... SET ...`` Cypher queries.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# ---------------------------------------------------------------------------
# Idempotent Neo4j DDL: 7 UNIQUE Constraints + 4 Secondary Lookup Indexes
# ---------------------------------------------------------------------------

UNIQUE_CONSTRAINTS: tuple[str, ...] = (
    "CREATE CONSTRAINT mfr_id_unique IF NOT EXISTS "
    "FOR (n:Manufacturer) REQUIRE n.mfr_id IS UNIQUE",
    "CREATE CONSTRAINT vehicle_key_unique IF NOT EXISTS "
    "FOR (n:Vehicle) REQUIRE n.vehicle_key IS UNIQUE",
    "CREATE CONSTRAINT component_id_unique IF NOT EXISTS "
    "FOR (n:Component) REQUIRE n.component_id IS UNIQUE",
    "CREATE CONSTRAINT recall_campaign_id_unique IF NOT EXISTS "
    "FOR (n:Recall) REQUIRE n.campaign_id IS UNIQUE",
    "CREATE CONSTRAINT inv_action_number_unique IF NOT EXISTS "
    "FOR (n:Investigation) REQUIRE n.action_number IS UNIQUE",
    "CREATE CONSTRAINT tsb_nhtsa_id_unique IF NOT EXISTS "
    "FOR (n:TSB) REQUIRE n.nhtsa_id IS UNIQUE",
    "CREATE CONSTRAINT dtc_code_unique IF NOT EXISTS "
    "FOR (n:DTC) REQUIRE n.code IS UNIQUE",
)

SECONDARY_INDEXES: tuple[str, ...] = (
    "CREATE INDEX vehicle_make_model_year_idx IF NOT EXISTS "
    "FOR (n:Vehicle) ON (n.make, n.model, n.year)",
    "CREATE INDEX component_l1_category_idx IF NOT EXISTS "
    "FOR (n:Component) ON (n.l1_category)",
    "CREATE INDEX recall_urgent_flags_idx IF NOT EXISTS "
    "FOR (n:Recall) ON (n.do_not_drive, n.park_outside)",
    "CREATE INDEX investigation_status_idx IF NOT EXISTS "
    "FOR (n:Investigation) ON (n.status)",
)

CONSTRAINTS_AND_INDEXES: tuple[str, ...] = UNIQUE_CONSTRAINTS + SECONDARY_INDEXES


# ---------------------------------------------------------------------------
# Declarative Batch Load Specs (7 Node Tables -> 11 Edge Tables)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadSpec:
    """Mapping from a Gold Graph Parquet table to its idempotent Cypher loader."""

    table_name: str
    filename: str
    entity_kind: Literal["node", "edge"]
    neo4j_name: str  # Node label (e.g. "Vehicle") or Relationship type (e.g. "AFFECTS")
    cypher: str


NODE_LOAD_SPECS: tuple[LoadSpec, ...] = (
    LoadSpec(
        table_name="nodes_manufacturer",
        filename="nodes_manufacturer.parquet",
        entity_kind="node",
        neo4j_name="Manufacturer",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:Manufacturer {mfr_id: row.mfr_id}) "
            "SET n.name_canonical = row.name_canonical, "
            "    n.raw_aliases = row.raw_aliases"
        ),
    ),
    LoadSpec(
        table_name="nodes_vehicle",
        filename="nodes_vehicle.parquet",
        entity_kind="node",
        neo4j_name="Vehicle",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:Vehicle {vehicle_key: row.vehicle_key}) "
            "SET n.make = row.make, "
            "    n.model = row.model, "
            "    n.year = row.year, "
            "    n.vclasses = row.vclasses, "
            "    n.fuel_types = row.fuel_types, "
            "    n.drive_types = row.drive_types, "
            "    n.powertrain_signatures = row.powertrain_signatures, "
            "    n.mpg_comb_min = row.mpg_comb_min, "
            "    n.mpg_comb_max = row.mpg_comb_max, "
            "    n.is_ev_available = row.is_ev_available"
        ),
    ),
    LoadSpec(
        table_name="nodes_component",
        filename="nodes_component.parquet",
        entity_kind="node",
        neo4j_name="Component",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:Component {component_id: row.component_id}) "
            "SET n.name_canonical = row.name_canonical, "
            "    n.l1_category = row.l1_category, "
            "    n.l2_subcategory = row.l2_subcategory"
        ),
    ),
    LoadSpec(
        table_name="nodes_recall",
        filename="nodes_recall.parquet",
        entity_kind="node",
        neo4j_name="Recall",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:Recall {campaign_id: row.campaign_id}) "
            "SET n.campaign_id_9 = row.campaign_id_9, "
            "    n.mfg_camp_no = row.mfg_camp_no, "
            "    n.report_date = row.report_date, "
            "    n.units_affected = row.units_affected, "
            "    n.influenced_by = row.influenced_by, "
            "    n.do_not_drive = row.do_not_drive, "
            "    n.park_outside = row.park_outside, "
            "    n.completion_rate_pct = row.completion_rate_pct, "
            "    n.recall_link = row.recall_link, "
            "    n.subject = row.subject, "
            "    n.defect_summary = row.defect_summary, "
            "    n.consequence = row.consequence, "
            "    n.remedy = row.remedy, "
            "    n.mfr_part_numbers = row.mfr_part_numbers"
        ),
    ),
    LoadSpec(
        table_name="nodes_investigation",
        filename="nodes_investigation.parquet",
        entity_kind="node",
        neo4j_name="Investigation",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:Investigation {action_number: row.action_number}) "
            "SET n.inv_type = row.inv_type, "
            "    n.status = row.status, "
            "    n.open_date = row.open_date, "
            "    n.close_date = row.close_date, "
            "    n.subject = row.subject, "
            "    n.summary = row.summary"
        ),
    ),
    LoadSpec(
        table_name="nodes_tsb",
        filename="nodes_tsb.parquet",
        entity_kind="node",
        neo4j_name="TSB",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:TSB {nhtsa_id: row.nhtsa_id}) "
            "SET n.tsb_doc_id = row.tsb_doc_id, "
            "    n.comm_type = row.comm_type, "
            "    n.date_added = row.date_added, "
            "    n.mfr_comm_date = row.mfr_comm_date, "
            "    n.mfr_campaign_sw_id = row.mfr_campaign_sw_id, "
            "    n.pdf_url = row.pdf_url, "
            "    n.summary_short = row.summary_short"
        ),
    ),
    LoadSpec(
        table_name="nodes_dtc",
        filename="nodes_dtc.parquet",
        entity_kind="node",
        neo4j_name="DTC",
        cypher=(
            "UNWIND $rows AS row "
            "MERGE (n:DTC {code: row.code}) "
            "SET n.title = row.title, "
            "    n.description = row.description, "
            "    n.system = row.system, "
            "    n.scope = row.scope, "
            "    n.subsystem = row.subsystem, "
            "    n.affected_components = row.affected_components, "
            "    n.symptoms = row.symptoms"
        ),
    ),
)

EDGE_LOAD_SPECS: tuple[LoadSpec, ...] = (
    LoadSpec(
        table_name="edges_mfr_vehicle",
        filename="edges_mfr_vehicle.parquet",
        entity_kind="edge",
        neo4j_name="PRODUCES",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (m:Manufacturer {mfr_id: row.mfr_id}) "
            "MATCH (v:Vehicle {vehicle_key: row.vehicle_key}) "
            "MERGE (m)-[:PRODUCES]->(v)"
        ),
    ),
    LoadSpec(
        table_name="edges_vehicle_powertrain",
        filename="edges_vehicle_powertrain.parquet",
        entity_kind="edge",
        neo4j_name="SHARES_POWERTRAIN_WITH",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (a:Vehicle {vehicle_key: row.vehicle_a}) "
            "MATCH (b:Vehicle {vehicle_key: row.vehicle_b}) "
            "MERGE (a)-[r:SHARES_POWERTRAIN_WITH {shared_signature: row.shared_signature}]->(b) "
            "SET r.powertrain_kind = row.powertrain_kind"
        ),
    ),
    LoadSpec(
        table_name="edges_vehicle_defect_stats",
        filename="edges_vehicle_defect_stats.parquet",
        entity_kind="edge",
        neo4j_name="HAS_DEFECT_STATS",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (v:Vehicle {vehicle_key: row.vehicle_key}) "
            "MATCH (c:Component {component_id: row.component_id}) "
            "MERGE (v)-[r:HAS_DEFECT_STATS]->(c) "
            "SET r.complaint_count = row.complaint_count, "
            "    r.crash_count = row.crash_count, "
            "    r.fire_count = row.fire_count, "
            "    r.injury_count = row.injury_count, "
            "    r.death_count = row.death_count, "
            "    r.towed_count = row.towed_count, "
            "    r.medical_attn_count = row.medical_attn_count, "
            "    r.avg_mileage_valid = row.avg_mileage_valid, "
            "    r.latest_complaint_date = row.latest_complaint_date"
        ),
    ),
    LoadSpec(
        table_name="edges_recall_vehicle",
        filename="edges_recall_vehicle.parquet",
        entity_kind="edge",
        neo4j_name="AFFECTS",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (r:Recall {campaign_id: row.campaign_id}) "
            "MATCH (v:Vehicle {vehicle_key: row.vehicle_key}) "
            "MERGE (r)-[:AFFECTS]->(v)"
        ),
    ),
    LoadSpec(
        table_name="edges_recall_component",
        filename="edges_recall_component.parquet",
        entity_kind="edge",
        neo4j_name="TARGETS_COMPONENT",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (r:Recall {campaign_id: row.campaign_id}) "
            "MATCH (c:Component {component_id: row.component_id}) "
            "MERGE (r)-[:TARGETS_COMPONENT]->(c)"
        ),
    ),
    LoadSpec(
        table_name="edges_inv_vehicle",
        filename="edges_inv_vehicle.parquet",
        entity_kind="edge",
        neo4j_name="INVESTIGATES",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (i:Investigation {action_number: row.action_number}) "
            "MATCH (v:Vehicle {vehicle_key: row.vehicle_key}) "
            "MERGE (i)-[:INVESTIGATES]->(v)"
        ),
    ),
    LoadSpec(
        table_name="edges_inv_component",
        filename="edges_inv_component.parquet",
        entity_kind="edge",
        neo4j_name="FOCUSES_ON",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (i:Investigation {action_number: row.action_number}) "
            "MATCH (c:Component {component_id: row.component_id}) "
            "MERGE (i)-[:FOCUSES_ON]->(c)"
        ),
    ),
    LoadSpec(
        table_name="edges_inv_recall",
        filename="edges_inv_recall.parquet",
        entity_kind="edge",
        neo4j_name="LED_TO",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (i:Investigation {action_number: row.action_number}) "
            "MATCH (r:Recall {campaign_id: row.campaign_id}) "
            "MERGE (i)-[:LED_TO]->(r)"
        ),
    ),
    LoadSpec(
        table_name="edges_tsb_vehicle",
        filename="edges_tsb_vehicle.parquet",
        entity_kind="edge",
        neo4j_name="APPLIES_TO",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (t:TSB {nhtsa_id: row.nhtsa_id}) "
            "MATCH (v:Vehicle {vehicle_key: row.vehicle_key}) "
            "MERGE (t)-[:APPLIES_TO]->(v)"
        ),
    ),
    LoadSpec(
        table_name="edges_tsb_component",
        filename="edges_tsb_component.parquet",
        entity_kind="edge",
        neo4j_name="ADDRESSES_COMPONENT",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (t:TSB {nhtsa_id: row.nhtsa_id}) "
            "MATCH (c:Component {component_id: row.component_id}) "
            "MERGE (t)-[:ADDRESSES_COMPONENT]->(c)"
        ),
    ),
    LoadSpec(
        table_name="edges_dtc_component",
        filename="edges_dtc_component.parquet",
        entity_kind="edge",
        neo4j_name="MAPS_TO_COMPONENT",
        cypher=(
            "UNWIND $rows AS row "
            "MATCH (d:DTC {code: row.code}) "
            "MATCH (c:Component {component_id: row.component_id}) "
            "MERGE (d)-[r:MAPS_TO_COMPONENT]->(c) "
            "SET r.mapping_method = row.mapping_method, "
            "    r.confidence = row.confidence"
        ),
    ),
)

ALL_LOAD_SPECS: tuple[LoadSpec, ...] = NODE_LOAD_SPECS + EDGE_LOAD_SPECS
