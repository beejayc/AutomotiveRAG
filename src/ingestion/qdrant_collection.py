"""Section 4.1: Unified Qdrant Collection Design & Schema Specification.

Defines the single unified ``automotive_safety_v1`` collection spanning all 5
document types (``recall``, ``tsb``, ``complaint``, ``investigation``, ``dtc``)
with authority-level filtering (``source_authority``) and array-aware payload
indexes for Qdrant Cloud Free Tier (1 GB RAM).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

COLLECTION_NAME: str = "automotive_safety_v1"

DOC_TYPE_AUTHORITY_MAP: dict[str, str] = {
    "recall": "official_safety",
    "tsb": "dealer_bulletin",
    "complaint": "owner_report",
    "investigation": "official_safety",
    "dtc": "diagnostic_ref",
}

VALID_DOC_TYPES: frozenset[str] = frozenset(DOC_TYPE_AUTHORITY_MAP.keys())
VALID_SOURCE_AUTHORITIES: frozenset[str] = frozenset(DOC_TYPE_AUTHORITY_MAP.values())


@dataclass(frozen=True)
class PayloadIndexSpec:
    """Qdrant payload field index definition."""

    field_name: str
    field_schema: str  # "keyword" | "integer" | "bool"
    is_array: bool
    purpose: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_name": self.field_name,
            "field_schema": self.field_schema,
            "is_array": self.is_array,
            "purpose": self.purpose,
        }


PAYLOAD_INDEX_SPECS: tuple[PayloadIndexSpec, ...] = (
    PayloadIndexSpec("doc_type", "keyword", False, "Filter by recall, tsb, complaint, investigation, dtc"),
    PayloadIndexSpec("source_authority", "keyword", False, "Enforce safety guardrail (official_safety / dealer_bulletin / owner_report / diagnostic_ref)"),
    PayloadIndexSpec("makes", "keyword", True, "Multi-make support across Recalls, TSBs, Investigations"),
    PayloadIndexSpec("models", "keyword", True, "Multi-model support across Recalls, TSBs, Investigations"),
    PayloadIndexSpec("years", "integer", True, "Multi-year filtering"),
    PayloadIndexSpec("vehicle_keys", "keyword", True, "Exact vehicle join key shared with Knowledge Graph & vPIC"),
    PayloadIndexSpec("component_l1s", "keyword", True, "Multi-component L1 support"),
    PayloadIndexSpec("component_ids", "keyword", True, "Exact component join key shared with Knowledge Graph"),
    PayloadIndexSpec("campaign_ids", "keyword", True, "Exact recall lookup & Graph join"),
    PayloadIndexSpec("dtc_codes", "keyword", True, "Exact OBD-II code filter on DTC cards + complaints"),
    PayloadIndexSpec("crash_flag", "bool", False, "Severity filtering on complaints"),
    PayloadIndexSpec("fire_flag", "bool", False, "Severity filtering on complaints"),
    PayloadIndexSpec("do_not_drive", "bool", False, "Urgent May 2025 NHTSA consumer safety advisory on recalls"),
    PayloadIndexSpec("park_outside", "bool", False, "Urgent May 2025 NHTSA consumer safety advisory on recalls"),
    PayloadIndexSpec("event_date", "integer", False, "Recency filtering (YYYYMMDD)"),
)


def get_source_authority(doc_type: str) -> str:
    """Resolve canonical ``source_authority`` for a ``doc_type``."""
    if doc_type not in DOC_TYPE_AUTHORITY_MAP:
        raise ValueError(
            f"Unsupported doc_type={doc_type!r}; expected one of {sorted(VALID_DOC_TYPES)}"
        )
    return DOC_TYPE_AUTHORITY_MAP[doc_type]


def build_collection_schema(
    *,
    collection_name: str = COLLECTION_NAME,
    dense_dim: int = 768,
    dense_distance: str = "Cosine",
    quantization_type: str = "int8",
    always_ram: bool = True,
) -> dict[str, Any]:
    """Build the Qdrant ``collection_schema.json`` configuration per Sections 4.1 & 4.5."""
    return {
        "schema_version": "4.1",
        "collection_name": collection_name,
        "vectors": {
            "dense": {
                "size": dense_dim,
                "distance": dense_distance,
                "on_disk": False,
                "quantization_config": {
                    "scalar": {
                        "type": quantization_type,
                        "always_ram": always_ram,
                    }
                },
            }
        },
        "sparse_vectors": {
            "sparse": {
                "model": "Qdrant/bm25",
                "modifier": "idf",
            }
        },
        "doc_type_authority_map": dict(DOC_TYPE_AUTHORITY_MAP),
        "payload_indexes": [spec.to_dict() for spec in PAYLOAD_INDEX_SPECS],
    }


def emit_collection_schema(
    output_path: Path | str,
    *,
    collection_name: str = COLLECTION_NAME,
    dense_dim: int = 768,
) -> Path:
    """Write ``collection_schema.json`` to disk."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    schema = build_collection_schema(
        collection_name=collection_name, dense_dim=dense_dim
    )
    out.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return out
