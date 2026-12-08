"""Neo4j AuraDB Knowledge Graph retriever (5 parameterized templates + guarded Text-to-Cypher).

Implements :class:`~rag.retrieval.base.RetrieverAdapter` with
``datasource_name = "knowledge_graph"`` and verbalizes graph traversal results
into grounded :class:`~rag.schemas.EvidenceItem` passages with structured
:class:`~rag.schemas.GraphRelationship` paths ready for ``gemini-decision-1``
grading and UI surfacing.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from rag.config import DOC_TYPE_AUTHORITY_MAP
from rag.retrieval.cypher_guard import UnsafeCypherError, validate_readonly_cypher
from rag.schemas import (
    DocType,
    EvidenceItem,
    GraphIntent,
    GraphRelationship,
    SubQuery,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 5 Parameterized Read-Only Cypher Templates
# ---------------------------------------------------------------------------

_CYPHER_SHARED_POWERTRAIN = """
MATCH (v:Vehicle)-[sp:SHARES_POWERTRAIN_WITH]-(peer:Vehicle)
WHERE (size($vehicle_keys) > 0 AND v.vehicle_key IN $vehicle_keys)
   OR (
        size($vehicle_keys) = 0
        AND (size($makes) = 0 OR v.make IN $makes)
        AND (size($models) = 0 OR v.model IN $models)
        AND (size($years) = 0 OR v.year IN $years)
      )
OPTIONAL MATCH (r:Recall)-[:AFFECTS]->(peer)
OPTIONAL MATCH (inv:Investigation)-[:INVESTIGATES]->(peer)
RETURN v.vehicle_key AS source_vehicle,
       peer.vehicle_key AS peer_vehicle,
       sp.shared_signature AS shared_signature,
       sp.powertrain_kind AS powertrain_kind,
       r.campaign_id AS campaign_id,
       r.subject AS recall_subject,
       r.defect_summary AS defect_summary,
       r.consequence AS consequence,
       r.remedy AS remedy,
       r.do_not_drive AS do_not_drive,
       r.park_outside AS park_outside,
       r.recall_link AS recall_link,
       r.report_date AS report_date,
       inv.action_number AS action_number,
       inv.status AS inv_status,
       inv.subject AS inv_subject
ORDER BY coalesce(r.do_not_drive, false) DESC,
         coalesce(r.park_outside, false) DESC,
         r.campaign_id DESC
LIMIT $limit
""".strip()

_CYPHER_INVESTIGATION_LINEAGE = """
MATCH (inv:Investigation)-[:LED_TO]->(r:Recall)
OPTIONAL MATCH (inv)-[:INVESTIGATES]->(v:Vehicle)
OPTIONAL MATCH (inv)-[:FOCUSES_ON]->(c:Component)
WHERE (size($campaign_ids) > 0 AND r.campaign_id IN $campaign_ids)
   OR (size($vehicle_keys) > 0 AND v.vehicle_key IN $vehicle_keys)
   OR (
        size($campaign_ids) = 0 AND size($vehicle_keys) = 0
        AND (size($makes) = 0 OR v.make IN $makes)
        AND (size($models) = 0 OR v.model IN $models)
        AND (size($years) = 0 OR v.year IN $years)
      )
RETURN inv.action_number AS action_number,
       inv.inv_type AS inv_type,
       inv.status AS status,
       inv.open_date AS open_date,
       inv.close_date AS close_date,
       inv.subject AS inv_subject,
       r.campaign_id AS campaign_id,
       r.subject AS recall_subject,
       r.defect_summary AS defect_summary,
       r.remedy AS remedy,
       r.do_not_drive AS do_not_drive,
       r.park_outside AS park_outside,
       r.recall_link AS recall_link,
       r.report_date AS report_date,
       collect(DISTINCT v.vehicle_key)[0..5] AS vehicle_keys,
       collect(DISTINCT c.component_id)[0..3] AS component_ids,
       collect(DISTINCT c.name_canonical)[0..3] AS component_names
ORDER BY coalesce(r.do_not_drive, false) DESC,
         coalesce(r.park_outside, false) DESC,
         inv.open_date DESC
LIMIT $limit
""".strip()

_CYPHER_DEFECT_STATS = """
MATCH (v:Vehicle)-[s:HAS_DEFECT_STATS]->(c:Component)
WHERE (size($vehicle_keys) > 0 AND v.vehicle_key IN $vehicle_keys)
   OR (
        size($vehicle_keys) = 0
        AND (size($makes) = 0 OR v.make IN $makes)
        AND (size($models) = 0 OR v.model IN $models)
        AND (size($years) = 0 OR v.year IN $years)
      )
RETURN v.vehicle_key AS vehicle_key,
       v.make AS make,
       v.model AS model,
       v.year AS year,
       c.component_id AS component_id,
       c.name_canonical AS component_name,
       s.complaint_count AS complaint_count,
       s.crash_count AS crash_count,
       s.fire_count AS fire_count,
       s.injury_count AS injury_count,
       s.death_count AS death_count,
       s.towed_count AS towed_count,
       s.medical_attn_count AS medical_attn_count,
       s.avg_mileage_valid AS avg_mileage_valid,
       s.latest_complaint_date AS latest_complaint_date
ORDER BY s.death_count DESC,
         s.fire_count DESC,
         s.crash_count DESC,
         s.complaint_count DESC
LIMIT $limit
""".strip()

_CYPHER_DTC_COMPONENT_BRIDGE = """
MATCH (d:DTC)-[m:MAPS_TO_COMPONENT]->(c:Component)
WHERE size($dtc_codes) = 0 OR d.code IN $dtc_codes
OPTIONAL MATCH (r:Recall)-[:TARGETS_COMPONENT]->(c)
OPTIONAL MATCH (r)-[:AFFECTS]->(rv:Vehicle)
WHERE size($vehicle_keys) = 0 OR rv.vehicle_key IN $vehicle_keys
   OR (size($makes) > 0 AND rv.make IN $makes)
OPTIONAL MATCH (t:TSB)-[:ADDRESSES_COMPONENT]->(c)
OPTIONAL MATCH (t)-[:APPLIES_TO]->(tv:Vehicle)
WHERE size($vehicle_keys) = 0 OR tv.vehicle_key IN $vehicle_keys
   OR (size($makes) > 0 AND tv.make IN $makes)
RETURN d.code AS dtc_code,
       d.title AS dtc_title,
       d.subsystem AS dtc_subsystem,
       c.component_id AS component_id,
       c.name_canonical AS component_name,
       m.mapping_method AS mapping_method,
       m.confidence AS confidence,
       r.campaign_id AS campaign_id,
       r.subject AS recall_subject,
       r.defect_summary AS defect_summary,
       r.do_not_drive AS do_not_drive,
       r.park_outside AS park_outside,
       r.recall_link AS recall_link,
       rv.vehicle_key AS recall_vehicle_key,
       t.nhtsa_id AS tsb_nhtsa_id,
       t.summary_short AS tsb_summary,
       t.pdf_url AS tsb_pdf_url,
       tv.vehicle_key AS tsb_vehicle_key
ORDER BY coalesce(r.do_not_drive, false) DESC,
         coalesce(r.park_outside, false) DESC,
         m.confidence DESC
LIMIT $limit
""".strip()

_CYPHER_OEM_SAFETY_ROLLUP = """
MATCH (m:Manufacturer)-[:PRODUCES]->(v:Vehicle)<-[:AFFECTS]-(r:Recall)
WHERE (size($makes) = 0 OR m.mfr_id IN $makes)
  AND (size($models) = 0 OR v.model IN $models)
  AND (size($years) = 0 OR v.year IN $years)
  AND (size($vehicle_keys) = 0 OR v.vehicle_key IN $vehicle_keys)
  AND (NOT $urgent_only OR r.do_not_drive = true OR r.park_outside = true)
OPTIONAL MATCH (r)-[:TARGETS_COMPONENT]->(c:Component)
RETURN m.mfr_id AS mfr_id,
       v.vehicle_key AS vehicle_key,
       r.campaign_id AS campaign_id,
       r.subject AS recall_subject,
       r.defect_summary AS defect_summary,
       r.remedy AS remedy,
       r.units_affected AS units_affected,
       r.do_not_drive AS do_not_drive,
       r.park_outside AS park_outside,
       r.recall_link AS recall_link,
       r.report_date AS report_date,
       collect(DISTINCT c.name_canonical)[0..3] AS component_names
ORDER BY coalesce(r.do_not_drive, false) DESC,
         coalesce(r.park_outside, false) DESC,
         coalesce(r.units_affected, 0) DESC
LIMIT $limit
""".strip()

_TEXT_TO_CYPHER_SYSTEM_PROMPT = """You translate automotive safety questions into a SINGLE read-only Neo4j Cypher query.

Neo4j Schema:
- Nodes:
  - (:Manufacturer {mfr_id, name_canonical})
  - (:Vehicle {vehicle_key, make, model, year, is_ev_available})
  - (:Component {component_id, name_canonical, l1_category, l2_subcategory})
  - (:Recall {campaign_id, subject, defect_summary, remedy, units_affected, do_not_drive, park_outside, recall_link, report_date})
  - (:Investigation {action_number, inv_type, status, open_date, close_date, subject})
  - (:TSB {nhtsa_id, tsb_doc_id, comm_type, pdf_url, summary_short})
  - (:DTC {code, title, system, subsystem})
- Relationships:
  - (:Manufacturer)-[:PRODUCES]->(:Vehicle)
  - (:Vehicle)-[:SHARES_POWERTRAIN_WITH {shared_signature, powertrain_kind}]-(:Vehicle)
  - (:Vehicle)-[:HAS_DEFECT_STATS {complaint_count, crash_count, fire_count, injury_count, death_count, avg_mileage_valid, latest_complaint_date}]->(:Component)
  - (:Recall)-[:AFFECTS]->(:Vehicle)
  - (:Recall)-[:TARGETS_COMPONENT]->(:Component)
  - (:Investigation)-[:INVESTIGATES]->(:Vehicle)
  - (:Investigation)-[:FOCUSES_ON]->(:Component)
  - (:Investigation)-[:LED_TO]->(:Recall)
  - (:TSB)-[:APPLIES_TO]->(:Vehicle)
  - (:TSB)-[:ADDRESSES_COMPONENT]->(:Component)
  - (:DTC)-[:MAPS_TO_COMPONENT {mapping_method, confidence}]->(:Component)

Rules:
- Output ONLY a single read-only Cypher query (MATCH ... RETURN ... LIMIT N).
- NEVER use CREATE, MERGE, DELETE, DETACH, SET, REMOVE, DROP, CALL, LOAD CSV, FOREACH, APOC, DBMS, or semicolons.
- Uppercase makes/models/DTC codes (e.g. 'FORD', 'F-150', 'P0301').
- Always include a LIMIT <= 15.
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _deterministic_point_id(doc_type: str, source_id: str, suffix: str = "graph") -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{doc_type}:{source_id}:{suffix}"))


def _date_iso_to_int(date_iso: str | None) -> int | None:
    if not date_iso:
        return None
    digits = "".join(ch for ch in str(date_iso) if ch.isdigit())
    if len(digits) == 8:
        return int(digits)
    return None


def _infer_graph_intent(sub_query: SubQuery) -> GraphIntent:
    """Resolve explicit ``sub_query.graph_intent`` or infer the best Cypher template."""
    if sub_query.graph_intent is not None:
        return sub_query.graph_intent

    q_lower = sub_query.query_text.lower()
    if sub_query.dtc_codes:
        return "dtc_component_bridge"
    if any(kw in q_lower for kw in ("powertrain", "shared engine", "sibling", "same engine", "platform")):
        return "shared_powertrain"
    if sub_query.campaign_ids or any(kw in q_lower for kw in ("investigation", "led to", "lineage", "probe", "odi")):
        return "investigation_lineage"
    if any(kw in q_lower for kw in ("defect stats", "complaint count", "most complaints", "most common", "fire count", "crash count")):
        return "defect_stats"
    if sub_query.makes or any(kw in q_lower for kw in ("do not drive", "park outside", "manufacturer", "oem")):
        return "oem_safety_rollup"
    return "custom_cypher"


def _build_template_params(sub_query: SubQuery, limit: int) -> dict[str, Any]:
    q_lower = sub_query.query_text.lower()
    return {
        "vehicle_keys": [v.strip().upper() for v in sub_query.vehicle_keys if v.strip()],
        "makes": [m.strip().upper() for m in sub_query.makes if m.strip()],
        "models": [m.strip().upper() for m in sub_query.models if m.strip()],
        "years": list(sub_query.years),
        "campaign_ids": [c.strip().upper() for c in sub_query.campaign_ids if c.strip()],
        "dtc_codes": [d.strip().upper() for d in sub_query.dtc_codes if d.strip()],
        "urgent_only": ("do not drive" in q_lower or "park outside" in q_lower),
        "limit": limit,
    }


# ---------------------------------------------------------------------------
# Neo4jGraphRetriever Adapter
# ---------------------------------------------------------------------------


class Neo4jGraphRetriever:
    """Hybrid Knowledge Graph retriever backed by Neo4j AuraDB (async driver)."""

    datasource_name: str = "knowledge_graph"

    def __init__(
        self,
        driver: Any,
        *,
        database: str = "neo4j",
        fast_llm: Any | None = None,
        enable_text_to_cypher: bool = True,
        max_results: int = 15,
        timeout_seconds: float = 6.0,
    ) -> None:
        self._driver = driver
        self._database = database
        self._fast_llm = fast_llm
        self._enable_text_to_cypher = enable_text_to_cypher
        self._max_results = max_results
        self._timeout_seconds = timeout_seconds

    async def _execute_read_query(
        self, cypher: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Execute a read-only Cypher query inside ``session.execute_read`` with timeout."""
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

    async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]:
        """Execute the selected Cypher template or guarded Text-to-Cypher fallback."""
        intent = _infer_graph_intent(sub_query)
        limit = min(sub_query.top_k, self._max_results)

        try:
            if intent == "shared_powertrain":
                rows = await self._execute_read_query(
                    _CYPHER_SHARED_POWERTRAIN, _build_template_params(sub_query, limit)
                )
                return self._verbalize_shared_powertrain(rows, sub_query.id)

            if intent == "investigation_lineage":
                rows = await self._execute_read_query(
                    _CYPHER_INVESTIGATION_LINEAGE, _build_template_params(sub_query, limit)
                )
                return self._verbalize_investigation_lineage(rows, sub_query.id)

            if intent == "defect_stats":
                rows = await self._execute_read_query(
                    _CYPHER_DEFECT_STATS, _build_template_params(sub_query, limit)
                )
                return self._verbalize_defect_stats(rows, sub_query.id)

            if intent == "dtc_component_bridge":
                rows = await self._execute_read_query(
                    _CYPHER_DTC_COMPONENT_BRIDGE, _build_template_params(sub_query, limit)
                )
                return self._verbalize_dtc_component_bridge(rows, sub_query.id)

            if intent == "oem_safety_rollup":
                rows = await self._execute_read_query(
                    _CYPHER_OEM_SAFETY_ROLLUP, _build_template_params(sub_query, limit)
                )
                return self._verbalize_oem_safety_rollup(rows, sub_query.id)

            # Fallback: guarded read-only Text-to-Cypher
            return await self._retrieve_custom_cypher(sub_query, limit)
        except Exception as exc:
            logger.warning(
                "Neo4jGraphRetriever failed closed (intent=%s, sub_query=%s): %s",
                intent,
                sub_query.id,
                exc,
            )
            return []

    # -----------------------------------------------------------------------
    # Guarded Read-Only Text-to-Cypher Fallback
    # -----------------------------------------------------------------------

    async def _retrieve_custom_cypher(
        self, sub_query: SubQuery, limit: int
    ) -> list[EvidenceItem]:
        if not self._enable_text_to_cypher or self._fast_llm is None:
            return []

        user_prompt = (
            f"Question: {sub_query.query_text}\n"
            f"Hints: vehicle_keys={sub_query.vehicle_keys}, makes={sub_query.makes}, "
            f"models={sub_query.models}, years={sub_query.years}, "
            f"dtc_codes={sub_query.dtc_codes}, campaign_ids={sub_query.campaign_ids}"
        )
        response = await self._fast_llm.ainvoke(
            [
                SystemMessage(content=_TEXT_TO_CYPHER_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]
        )
        raw_cypher = str(getattr(response, "content", response) or "").strip()
        try:
            safe_cypher = validate_readonly_cypher(raw_cypher, max_limit=limit)
        except UnsafeCypherError as exc:
            logger.warning("Blocked unsafe Text-to-Cypher query: %s", exc)
            return []

        rows = await self._execute_read_query(safe_cypher)
        return self._verbalize_custom_rows(rows, sub_query.id)

    # -----------------------------------------------------------------------
    # Natural-Language Verbalizers & GraphRelationship Extractors
    # -----------------------------------------------------------------------

    def _verbalize_shared_powertrain(
        self, rows: list[dict[str, Any]], sub_query_id: str
    ) -> list[EvidenceItem]:
        items: list[EvidenceItem] = []
        for idx, row in enumerate(rows):
            src_veh = str(row.get("source_vehicle") or "")
            peer_veh = str(row.get("peer_vehicle") or "")
            sig = str(row.get("shared_signature") or "")
            kind = str(row.get("powertrain_kind") or "powertrain")
            if not src_veh or not peer_veh:
                continue

            rels = [
                GraphRelationship(
                    source_label="Vehicle",
                    source_id=src_veh,
                    relationship="SHARES_POWERTRAIN_WITH",
                    target_label="Vehicle",
                    target_id=peer_veh,
                    summary=f"Shared {kind} powertrain ({sig})",
                )
            ]

            campaign_id = row.get("campaign_id")
            action_number = row.get("action_number")
            if campaign_id:
                cid = str(campaign_id)
                rels.append(
                    GraphRelationship(
                        source_label="Recall",
                        source_id=cid,
                        relationship="AFFECTS",
                        target_label="Vehicle",
                        target_id=peer_veh,
                        summary=str(row.get("recall_subject") or "Sibling vehicle safety recall"),
                    )
                )
                urgent_tags = []
                if row.get("do_not_drive"):
                    urgent_tags.append("DO NOT DRIVE")
                if row.get("park_outside"):
                    urgent_tags.append("PARK OUTSIDE")
                urgent_prefix = f" [{' / '.join(urgent_tags)}]" if urgent_tags else ""
                text = (
                    f"Knowledge Graph Shared-Powertrain Recall{urgent_prefix}: "
                    f"{src_veh} shares powertrain ({sig}) with sibling {peer_veh}, "
                    f"which is affected by NHTSA Recall {cid}. "
                    f"Subject: {row.get('recall_subject') or 'N/A'}. "
                    f"Defect: {row.get('defect_summary') or 'N/A'}. "
                    f"Remedy: {row.get('remedy') or 'Contact dealer'}."
                )
                doc_type: DocType = "recall"
                source_id = cid
                source_url = row.get("recall_link")
                campaign_ids = [cid]
                event_date = _date_iso_to_int(row.get("report_date"))
            elif action_number:
                act = str(action_number)
                rels.append(
                    GraphRelationship(
                        source_label="Investigation",
                        source_id=act,
                        relationship="INVESTIGATES",
                        target_label="Vehicle",
                        target_id=peer_veh,
                        summary=str(row.get("inv_subject") or "NHTSA investigation"),
                    )
                )
                text = (
                    f"Knowledge Graph Shared-Powertrain Investigation: "
                    f"{src_veh} shares powertrain ({sig}) with sibling {peer_veh}, "
                    f"which is under NHTSA Investigation {act} ({row.get('inv_status') or 'UNKNOWN'}): "
                    f"{row.get('inv_subject') or 'N/A'}."
                )
                doc_type = "investigation"
                source_id = act
                source_url = None
                campaign_ids = []
                event_date = None
            else:
                text = (
                    f"Knowledge Graph Shared Powertrain: {src_veh} shares the {kind} "
                    f"powertrain ({sig}) with sibling vehicle {peer_veh}."
                )
                doc_type = "dtc"
                source_id = f"graph:powertrain:{src_veh}:{peer_veh}"
                source_url = None
                campaign_ids = []
                event_date = None

            items.append(
                EvidenceItem(
                    point_id=_deterministic_point_id(doc_type, source_id, f"pt:{idx}"),
                    doc_type=doc_type,
                    source_authority=DOC_TYPE_AUTHORITY_MAP[doc_type],
                    source_id=source_id,
                    vehicle_keys=[src_veh, peer_veh],
                    campaign_ids=campaign_ids,
                    do_not_drive=bool(row.get("do_not_drive")),
                    park_outside=bool(row.get("park_outside")),
                    event_date=event_date,
                    source_url=source_url,
                    text=text,
                    retrieval_score=0.90,
                    sub_query_id=sub_query_id,
                    graph_relationships=rels,
                )
            )
        return items

    def _verbalize_investigation_lineage(
        self, rows: list[dict[str, Any]], sub_query_id: str
    ) -> list[EvidenceItem]:
        items: list[EvidenceItem] = []
        for idx, row in enumerate(rows):
            act = str(row.get("action_number") or "")
            cid = str(row.get("campaign_id") or "")
            if not act or not cid:
                continue

            vkeys = [str(v) for v in (row.get("vehicle_keys") or []) if v]
            comp_ids = [str(c) for c in (row.get("component_ids") or []) if c]
            comp_names = [str(c) for c in (row.get("component_names") or []) if c]

            rels = [
                GraphRelationship(
                    source_label="Investigation",
                    source_id=act,
                    relationship="LED_TO",
                    target_label="Recall",
                    target_id=cid,
                    summary=f"Investigation {act} ({row.get('status') or 'CLOSED'}) led to Recall {cid}",
                )
            ]
            for vk in vkeys[:2]:
                rels.append(
                    GraphRelationship(
                        source_label="Investigation",
                        source_id=act,
                        relationship="INVESTIGATES",
                        target_label="Vehicle",
                        target_id=vk,
                        summary=f"Investigated {vk}",
                    )
                )
            for cid_comp in comp_ids[:1]:
                rels.append(
                    GraphRelationship(
                        source_label="Investigation",
                        source_id=act,
                        relationship="FOCUSES_ON",
                        target_label="Component",
                        target_id=cid_comp,
                        summary=f"Focused on {cid_comp}",
                    )
                )

            comp_str = ", ".join(comp_names) if comp_names else "N/A"
            veh_str = ", ".join(vkeys) if vkeys else "multiple vehicles"
            text = (
                f"Knowledge Graph Investigation-to-Recall Lineage: NHTSA Investigation {act} "
                f"({row.get('inv_type') or 'INV'}, {row.get('status') or 'CLOSED'}, "
                f"opened {row.get('open_date') or 'N/A'}) led to Recall {cid}. "
                f"Vehicles: {veh_str}. Components: {comp_str}. "
                f"Subject: {row.get('recall_subject') or row.get('inv_subject') or 'N/A'}. "
                f"Defect: {row.get('defect_summary') or 'N/A'}. "
                f"Remedy: {row.get('remedy') or 'N/A'}."
            )
            items.append(
                EvidenceItem(
                    point_id=_deterministic_point_id("recall", cid, f"inv:{act}:{idx}"),
                    doc_type="recall",
                    source_authority="official_safety",
                    source_id=cid,
                    vehicle_keys=vkeys,
                    campaign_ids=[cid],
                    do_not_drive=bool(row.get("do_not_drive")),
                    park_outside=bool(row.get("park_outside")),
                    event_date=_date_iso_to_int(row.get("report_date")),
                    source_url=row.get("recall_link"),
                    text=text,
                    retrieval_score=0.92,
                    sub_query_id=sub_query_id,
                    graph_relationships=rels,
                )
            )
        return items

    def _verbalize_defect_stats(
        self, rows: list[dict[str, Any]], sub_query_id: str
    ) -> list[EvidenceItem]:
        items: list[EvidenceItem] = []
        for idx, row in enumerate(rows):
            vkey = str(row.get("vehicle_key") or "")
            comp_id = str(row.get("component_id") or "")
            comp_name = str(row.get("component_name") or comp_id)
            if not vkey or not comp_id:
                continue

            cmpl_cnt = int(row.get("complaint_count") or 0)
            crash_cnt = int(row.get("crash_count") or 0)
            fire_cnt = int(row.get("fire_count") or 0)
            inj_cnt = int(row.get("injury_count") or 0)
            death_cnt = int(row.get("death_count") or 0)
            towed_cnt = int(row.get("towed_count") or 0)
            avg_miles = row.get("avg_mileage_valid")
            miles_str = f"{avg_miles:,.0f} mi" if isinstance(avg_miles, (int, float)) else "N/A"

            source_id = f"graph:defect_stats:{vkey}:{comp_id}"
            summary = (
                f"{cmpl_cnt} owner complaints "
                f"({crash_cnt} crashes, {fire_cnt} fires, {death_cnt} deaths)"
            )
            text = (
                f"Unverified Owner Report Defect Statistics (Knowledge Graph): "
                f"{vkey} — {comp_name}: {cmpl_cnt} total complaints, "
                f"{crash_cnt} crashes, {fire_cnt} fires, {inj_cnt} injuries, "
                f"{death_cnt} deaths, {towed_cnt} towed; average reported mileage: {miles_str}."
            )
            items.append(
                EvidenceItem(
                    point_id=_deterministic_point_id("complaint", source_id, f"ds:{idx}"),
                    doc_type="complaint",
                    source_authority="owner_report",
                    source_id=source_id,
                    vehicle_keys=[vkey],
                    crash_flag=crash_cnt > 0,
                    fire_flag=fire_cnt > 0,
                    event_date=row.get("latest_complaint_date"),
                    text=text,
                    retrieval_score=0.88,
                    sub_query_id=sub_query_id,
                    graph_relationships=[
                        GraphRelationship(
                            source_label="Vehicle",
                            source_id=vkey,
                            relationship="HAS_DEFECT_STATS",
                            target_label="Component",
                            target_id=comp_id,
                            summary=summary,
                        )
                    ],
                )
            )
        return items

    def _verbalize_dtc_component_bridge(
        self, rows: list[dict[str, Any]], sub_query_id: str
    ) -> list[EvidenceItem]:
        items: list[EvidenceItem] = []
        for idx, row in enumerate(rows):
            code = str(row.get("dtc_code") or "")
            comp_id = str(row.get("component_id") or "")
            comp_name = str(row.get("component_name") or comp_id)
            if not code or not comp_id:
                continue

            rels = [
                GraphRelationship(
                    source_label="DTC",
                    source_id=code,
                    relationship="MAPS_TO_COMPONENT",
                    target_label="Component",
                    target_id=comp_id,
                    summary=f"{code} maps to {comp_name} ({row.get('mapping_method') or 'taxonomy'})",
                )
            ]

            campaign_id = row.get("campaign_id")
            tsb_id = row.get("tsb_nhtsa_id")
            if campaign_id:
                cid = str(campaign_id)
                rels.append(
                    GraphRelationship(
                        source_label="Recall",
                        source_id=cid,
                        relationship="TARGETS_COMPONENT",
                        target_label="Component",
                        target_id=comp_id,
                        summary=str(row.get("recall_subject") or f"Recall {cid}"),
                    )
                )
                vkeys = [str(row["recall_vehicle_key"])] if row.get("recall_vehicle_key") else []
                text = (
                    f"Knowledge Graph DTC-to-Recall Bridge: OBD-II code {code} "
                    f"({row.get('dtc_title') or 'N/A'}) maps to component {comp_name}, "
                    f"which is targeted by NHTSA Recall {cid}: "
                    f"{row.get('recall_subject') or row.get('defect_summary') or 'N/A'}."
                )
                doc_type: DocType = "recall"
                source_id = cid
                source_url = row.get("recall_link")
                campaign_ids = [cid]
            elif tsb_id:
                nid = str(tsb_id)
                rels.append(
                    GraphRelationship(
                        source_label="TSB",
                        source_id=nid,
                        relationship="ADDRESSES_COMPONENT",
                        target_label="Component",
                        target_id=comp_id,
                        summary=f"TSB {nid} addresses {comp_name}",
                    )
                )
                vkeys = [str(row["tsb_vehicle_key"])] if row.get("tsb_vehicle_key") else []
                text = (
                    f"Knowledge Graph DTC-to-TSB Bridge: OBD-II code {code} "
                    f"({row.get('dtc_title') or 'N/A'}) maps to component {comp_name}, "
                    f"addressed by dealer bulletin TSB {nid}: {row.get('tsb_summary') or 'N/A'}."
                )
                doc_type = "tsb"
                source_id = nid
                source_url = row.get("tsb_pdf_url")
                campaign_ids = []
            else:
                vkeys = []
                text = (
                    f"Knowledge Graph DTC Component Mapping: OBD-II code {code} "
                    f"({row.get('dtc_title') or 'N/A'}, subsystem {row.get('dtc_subsystem') or 'N/A'}) "
                    f"maps to NHTSA component {comp_name}."
                )
                doc_type = "dtc"
                source_id = code
                source_url = None
                campaign_ids = []

            items.append(
                EvidenceItem(
                    point_id=_deterministic_point_id(doc_type, source_id, f"dtc:{code}:{idx}"),
                    doc_type=doc_type,
                    source_authority=DOC_TYPE_AUTHORITY_MAP[doc_type],
                    source_id=source_id,
                    vehicle_keys=vkeys,
                    campaign_ids=campaign_ids,
                    dtc_codes=[code],
                    do_not_drive=bool(row.get("do_not_drive")),
                    park_outside=bool(row.get("park_outside")),
                    source_url=source_url,
                    text=text,
                    retrieval_score=0.89,
                    sub_query_id=sub_query_id,
                    graph_relationships=rels,
                )
            )
        return items

    def _verbalize_oem_safety_rollup(
        self, rows: list[dict[str, Any]], sub_query_id: str
    ) -> list[EvidenceItem]:
        items: list[EvidenceItem] = []
        for idx, row in enumerate(rows):
            mfr_id = str(row.get("mfr_id") or "")
            vkey = str(row.get("vehicle_key") or "")
            cid = str(row.get("campaign_id") or "")
            if not cid or not vkey:
                continue

            rels = [
                GraphRelationship(
                    source_label="Manufacturer",
                    source_id=mfr_id or vkey.split("|", 1)[0],
                    relationship="PRODUCES",
                    target_label="Vehicle",
                    target_id=vkey,
                    summary=f"{mfr_id} produces {vkey}",
                ),
                GraphRelationship(
                    source_label="Recall",
                    source_id=cid,
                    relationship="AFFECTS",
                    target_label="Vehicle",
                    target_id=vkey,
                    summary=str(row.get("recall_subject") or f"Recall {cid}"),
                ),
            ]
            units = row.get("units_affected")
            units_str = f"{units:,} units" if isinstance(units, int) else "unspecified units"
            comps = ", ".join(str(c) for c in (row.get("component_names") or []) if c) or "N/A"
            text = (
                f"Knowledge Graph OEM Safety Rollup: {mfr_id} {vkey} is affected by "
                f"NHTSA Recall {cid} ({units_str}; components: {comps}). "
                f"Subject: {row.get('recall_subject') or 'N/A'}. "
                f"Defect: {row.get('defect_summary') or 'N/A'}. "
                f"Remedy: {row.get('remedy') or 'N/A'}."
            )
            items.append(
                EvidenceItem(
                    point_id=_deterministic_point_id("recall", cid, f"oem:{vkey}:{idx}"),
                    doc_type="recall",
                    source_authority="official_safety",
                    source_id=cid,
                    vehicle_keys=[vkey],
                    campaign_ids=[cid],
                    do_not_drive=bool(row.get("do_not_drive")),
                    park_outside=bool(row.get("park_outside")),
                    event_date=_date_iso_to_int(row.get("report_date")),
                    source_url=row.get("recall_link"),
                    text=text,
                    retrieval_score=0.87,
                    sub_query_id=sub_query_id,
                    graph_relationships=rels,
                )
            )
        return items

    def _verbalize_custom_rows(
        self, rows: list[dict[str, Any]], sub_query_id: str
    ) -> list[EvidenceItem]:
        items: list[EvidenceItem] = []
        for idx, row in enumerate(rows):
            if not row:
                continue
            if row.get("campaign_id"):
                doc_type: DocType = "recall"
                source_id = str(row["campaign_id"])
            elif row.get("action_number"):
                doc_type = "investigation"
                source_id = str(row["action_number"])
            elif row.get("nhtsa_id"):
                doc_type = "tsb"
                source_id = str(row["nhtsa_id"])
            elif "complaint_count" in row:
                doc_type = "complaint"
                source_id = f"graph:custom_stats:{idx}"
            else:
                doc_type = "dtc"
                source_id = str(row.get("code") or f"graph:custom:{idx}")

            kv_summary = "; ".join(
                f"{k}={v}" for k, v in row.items() if v is not None and v != ""
            )
            items.append(
                EvidenceItem(
                    point_id=_deterministic_point_id(doc_type, source_id, f"custom:{idx}"),
                    doc_type=doc_type,
                    source_authority=DOC_TYPE_AUTHORITY_MAP[doc_type],
                    source_id=source_id,
                    do_not_drive=bool(row.get("do_not_drive")),
                    park_outside=bool(row.get("park_outside")),
                    crash_flag=bool(row.get("crash_count") or row.get("crash_flag")),
                    fire_flag=bool(row.get("fire_count") or row.get("fire_flag")),
                    source_url=row.get("recall_link") or row.get("pdf_url"),
                    text=f"Knowledge Graph Query Result: {kv_summary}",
                    retrieval_score=0.82,
                    sub_query_id=sub_query_id,
                )
            )
        return items
