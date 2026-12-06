"""Section 4.2: Document-Type-Aware Chunking & Contextual Headers.

Implements exact per-document chunking rules and contextual header templates
for all 5 unified collection document types:
- ``recall`` (``official_safety``): 1 atomic chunk if <= 600 tokens; else 2
  semantic chunks (``defect_consequence`` + ``official_remedy``) linked by
  ``parent_id = campaign_id``. Never splits an official remedy mid-sentence.
- ``tsb`` (``dealer_bulletin``): 1 atomic chunk per ``NHTSA ID Number`` if
  <= 600 tokens; else sentence-boundary split with 80-token overlap + repeated header.
- ``complaint`` (``owner_report``): 1 atomic chunk per ``ODINO``. Omits mileage
  from header when ``MILES`` is null / invalid.
- ``investigation`` (``official_safety``): 1 atomic chunk if <= 600 tokens; else
  sentence-boundary split with 80-token overlap + repeated header.
- ``dtc`` (``diagnostic_ref``): 1 atomic card per OBDex code using ``.en`` fields.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from ingestion.canonicalizer import derive_dtc_taxonomy
from ingestion.qdrant_collection import get_source_authority

DEFAULT_MAX_TOKENS: int = 600
DEFAULT_OVERLAP_TOKENS: int = 80

# Sentence boundary split: preserves trailing punctuation on each sentence
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


@dataclass
class ChunkRecord:
    """Single contextualized chunk ready for Section 4.3/4.4 vectorization & payload assembly."""

    doc_type: str
    source_authority: str
    source_id: str
    parent_id: str
    chunk_index: int
    chunk_kind: str  # "atomic" | "defect_consequence" | "official_remedy" | "window"
    header: str
    body: str
    text_dense: str
    token_estimate: int
    makes: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    years: list[int] = field(default_factory=list)
    vehicle_keys: list[str] = field(default_factory=list)
    component_l1s: list[str] = field(default_factory=list)
    component_ids: list[str] = field(default_factory=list)
    campaign_ids: list[str] = field(default_factory=list)
    dtc_codes: list[str] = field(default_factory=list)
    crash_flag: bool = False
    fire_flag: bool = False
    do_not_drive: bool = False
    park_outside: bool = False
    event_date: int | None = None
    source_url: str | None = None


# ---------------------------------------------------------------------------
# Token estimation, sentence splitting, and header formatting helpers
# ---------------------------------------------------------------------------


def estimate_tokens(text: str | None) -> int:
    """Conservative, zero-dependency token estimate aligned with ~4 chars/token BPE."""
    if not text or not text.strip():
        return 0
    words = text.split()
    char_est = math.ceil(len(text) / 4)
    word_est = math.ceil(len(words) * 1.3)
    return max(1, min(char_est, word_est) if abs(char_est - word_est) > 10 else max(char_est, word_est))


def split_sentences(text: str) -> list[str]:
    """Split text into sentences without cutting any sentence mid-sentence."""
    cleaned = text.strip()
    if not cleaned:
        return []
    parts = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    return parts if parts else [cleaned]


def chunk_by_sentence_overlap(
    text: str,
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
    header_tokens: int = 0,
) -> list[str]:
    """Split ``text`` on sentence boundaries with ``overlap_tokens`` overlap.

    Guarantees sentences are never split mid-sentence; if a single sentence
    alone exceeds the budget, it is emitted intact as its own chunk.
    """
    budget = max(50, max_tokens - header_tokens)
    sentences = split_sentences(text)
    if not sentences:
        return []

    sent_tokens = [estimate_tokens(s) for s in sentences]
    chunks: list[str] = []
    idx = 0
    n = len(sentences)

    while idx < n:
        cur_sents: list[str] = []
        cur_tok = 0
        start_idx = idx
        while idx < n:
            next_tok = sent_tokens[idx]
            if cur_sents and cur_tok + next_tok > budget:
                break
            cur_sents.append(sentences[idx])
            cur_tok += next_tok
            idx += 1

        chunks.append(" ".join(cur_sents))
        if idx >= n:
            break

        # Walk back to include up to overlap_tokens of trailing context sentences
        back_tok = 0
        back_idx = idx
        while back_idx > start_idx + 1 and back_tok + sent_tokens[back_idx - 1] <= overlap_tokens:
            back_idx -= 1
            back_tok += sent_tokens[back_idx]
        idx = back_idx

    return chunks


def _format_year_range(years: Sequence[int]) -> str:
    if not years:
        return "N/A"
    lo, hi = min(years), max(years)
    return str(lo) if lo == hi else f"{lo}-{hi}"


def _format_list_preview(items: Sequence[str], *, limit: int = 5) -> str:
    unique = [str(x) for x in items if x]
    if not unique:
        return "Unknown"
    if len(unique) <= limit:
        return ", ".join(unique)
    return f"{', '.join(unique[:limit])} (+{len(unique) - limit} more)"


def _join_dense(header: str, body: str) -> str:
    return f"{header}\n{body}".strip()


# ---------------------------------------------------------------------------
# 1. Recall Chunker (doc_type="recall", source_authority="official_safety")
# ---------------------------------------------------------------------------


def format_recall_header(rec: dict[str, Any]) -> str:
    """Format Recall contextual header per Section 4.2."""
    campaign_id = rec["campaign_id"]
    makes = _format_list_preview(rec.get("makes") or [], limit=3)
    models = _format_list_preview(rec.get("models") or [], limit=4)
    year_range = _format_year_range(rec.get("years") or [])
    comps = _format_list_preview(rec.get("component_l1s") or [], limit=3)

    flags: list[str] = []
    if rec.get("do_not_drive"):
        flags.append("DO NOT DRIVE")
    if rec.get("park_outside"):
        flags.append("PARK OUTSIDE")

    segments = [
        f"RECALL {campaign_id}",
        f"{makes} {models} ({year_range})",
        comps,
    ]
    if flags:
        segments.append(" / ".join(flags))
    return "[" + " | ".join(segments) + "]"


def chunk_recall(
    rec: dict[str, Any],
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> list[ChunkRecord]:
    """Chunk a deduplicated Recall campaign per Section 4.2.

    - <= 600 tokens -> 1 atomic chunk.
    - > 600 tokens -> 2 semantic chunks (``defect_consequence`` + ``official_remedy``)
      linked by ``parent_id = campaign_id``. Never splits ``official_remedy`` mid-sentence.
    """
    campaign_id = rec["campaign_id"]
    header = format_recall_header(rec)

    defect_parts: list[str] = []
    if rec.get("subject"):
        defect_parts.append(f"Subject: {rec['subject']}")
    if rec.get("desc_defect"):
        defect_parts.append(f"Defect: {rec['desc_defect']}")
    if rec.get("consequence_defect"):
        defect_parts.append(f"Consequence: {rec['consequence_defect']}")
    if rec.get("notes"):
        defect_parts.append(f"Notes: {rec['notes']}")
    defect_block = "\n".join(defect_parts).strip()

    remedy_text = (rec.get("corrective_action") or "").strip()
    remedy_block = f"Official Remedy: {remedy_text}" if remedy_text else ""

    combined_body = "\n".join(p for p in (defect_block, remedy_block) if p).strip()
    if not combined_body:
        combined_body = f"Recall campaign {campaign_id}."

    common = dict(
        doc_type="recall",
        source_authority=get_source_authority("recall"),
        source_id=campaign_id,
        parent_id=campaign_id,
        makes=list(rec.get("makes") or []),
        models=list(rec.get("models") or []),
        years=list(rec.get("years") or []),
        vehicle_keys=list(rec.get("affected_vehicle_keys") or []),
        component_l1s=list(rec.get("component_l1s") or []),
        component_ids=list(rec.get("component_ids") or []),
        campaign_ids=[campaign_id],
        do_not_drive=bool(rec.get("do_not_drive")),
        park_outside=bool(rec.get("park_outside")),
        event_date=rec.get("report_date_int"),
        source_url=rec.get("recall_link"),
    )

    combined_dense = _join_dense(header, combined_body)
    combined_tokens = estimate_tokens(combined_dense)

    if combined_tokens <= max_tokens or not (defect_block and remedy_block):
        return [
            ChunkRecord(
                chunk_index=0,
                chunk_kind="atomic",
                header=header,
                body=combined_body,
                text_dense=combined_dense,
                token_estimate=combined_tokens,
                **common,
            )
        ]

    # > 600 tokens -> 2 semantic chunks: defect_consequence + official_remedy
    c0_dense = _join_dense(header, defect_block)
    c1_dense = _join_dense(header, remedy_block)
    return [
        ChunkRecord(
            chunk_index=0,
            chunk_kind="defect_consequence",
            header=header,
            body=defect_block,
            text_dense=c0_dense,
            token_estimate=estimate_tokens(c0_dense),
            **common,
        ),
        ChunkRecord(
            chunk_index=1,
            chunk_kind="official_remedy",
            header=header,
            body=remedy_block,
            text_dense=c1_dense,
            token_estimate=estimate_tokens(c1_dense),
            **common,
        ),
    ]


# ---------------------------------------------------------------------------
# 2. TSB Chunker (doc_type="tsb", source_authority="dealer_bulletin")
# ---------------------------------------------------------------------------


def format_tsb_header(rec: dict[str, Any]) -> str:
    """Format TSB contextual header per Section 4.2."""
    nhtsa_id = rec["nhtsa_id"]
    doc_id = rec.get("tsb_doc_id") or "N/A"
    comm_type = rec.get("comm_type") or "Manufacturer Communication"
    makes = _format_list_preview(rec.get("makes") or [], limit=3)
    models = _format_list_preview(rec.get("models") or [], limit=4)
    year_range = _format_year_range(rec.get("years") or [])
    comps = _format_list_preview(rec.get("component_l1s") or [], limit=3)
    return (
        f"[TSB #{nhtsa_id} | Doc {doc_id} | {comm_type} | "
        f"{makes} {models} ({year_range}) | {comps}]"
    )


def chunk_tsb(
    rec: dict[str, Any],
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[ChunkRecord]:
    """Chunk a deduplicated TSB per Section 4.2 (atomic <= 600 tokens, else 80-token overlap)."""
    nhtsa_id = rec["nhtsa_id"]
    header = format_tsb_header(rec)
    body = (rec.get("summary") or "").strip() or f"TSB #{nhtsa_id}."

    common = dict(
        doc_type="tsb",
        source_authority=get_source_authority("tsb"),
        source_id=nhtsa_id,
        parent_id=nhtsa_id,
        makes=list(rec.get("makes") or []),
        models=list(rec.get("models") or []),
        years=list(rec.get("years") or []),
        vehicle_keys=list(rec.get("affected_vehicle_keys") or []),
        component_l1s=list(rec.get("component_l1s") or []),
        component_ids=list(rec.get("component_ids") or []),
        event_date=rec.get("date_added_int") or rec.get("mfr_comm_date_int"),
        source_url=rec.get("pdf_url"),
    )

    full_dense = _join_dense(header, body)
    full_tokens = estimate_tokens(full_dense)
    if full_tokens <= max_tokens:
        return [
            ChunkRecord(
                chunk_index=0,
                chunk_kind="atomic",
                header=header,
                body=body,
                text_dense=full_dense,
                token_estimate=full_tokens,
                **common,
            )
        ]

    windows = chunk_by_sentence_overlap(
        body,
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
        header_tokens=estimate_tokens(header),
    )
    chunks: list[ChunkRecord] = []
    for idx, win_body in enumerate(windows):
        win_dense = _join_dense(header, win_body)
        chunks.append(
            ChunkRecord(
                chunk_index=idx,
                chunk_kind="window",
                header=header,
                body=win_body,
                text_dense=win_dense,
                token_estimate=estimate_tokens(win_dense),
                **common,
            )
        )
    return chunks


# ---------------------------------------------------------------------------
# 3. Complaint Chunker (doc_type="complaint", source_authority="owner_report")
# ---------------------------------------------------------------------------


def format_complaint_header(rec: dict[str, Any]) -> str:
    """Format Complaint contextual header per Section 4.2 (omits mileage when null/invalid)."""
    odino = rec["odino"]
    year = rec.get("model_year") or "N/A"
    make = rec.get("make") or "UNKNOWN"
    model = rec.get("model") or "UNKNOWN"
    comps = _format_list_preview(rec.get("component_l1s") or [], limit=3)
    crash_yn = "Y" if rec.get("crash") else "N"
    fire_yn = "Y" if rec.get("fire") else "N"

    segments = [
        f"COMPLAINT #{odino}",
        f"{year} {make} {model}",
        comps,
        f"Crash:{crash_yn} Fire:{fire_yn}",
    ]
    if rec.get("mileage_valid") and rec.get("miles") is not None:
        segments.append(f"{rec['miles']:,} mi")

    return "[" + " | ".join(segments) + "]"


def chunk_complaint(rec: dict[str, Any]) -> list[ChunkRecord]:
    """Emit 1 atomic chunk per deduplicated complaint ``ODINO``."""
    odino = rec["odino"]
    header = format_complaint_header(rec)
    body = (rec.get("cdescr") or "").strip() or f"Owner complaint #{odino}."
    dense = _join_dense(header, body)

    make = rec.get("make")
    model = rec.get("model")
    year = rec.get("model_year")
    vkey = rec.get("vehicle_key")

    return [
        ChunkRecord(
            doc_type="complaint",
            source_authority=get_source_authority("complaint"),
            source_id=odino,
            parent_id=odino,
            chunk_index=0,
            chunk_kind="atomic",
            header=header,
            body=body,
            text_dense=dense,
            token_estimate=estimate_tokens(dense),
            makes=[make] if make else [],
            models=[model] if model else [],
            years=[int(year)] if year is not None else [],
            vehicle_keys=[vkey] if vkey else [],
            component_l1s=list(rec.get("component_l1s") or []),
            component_ids=list(rec.get("component_ids") or []),
            campaign_ids=list(rec.get("extracted_campaign_ids") or []),
            dtc_codes=list(rec.get("extracted_dtc_codes") or []),
            crash_flag=bool(rec.get("crash")),
            fire_flag=bool(rec.get("fire")),
            event_date=rec.get("event_date_int"),
            source_url=None,
        )
    ]


# ---------------------------------------------------------------------------
# 4. Investigation Chunker (doc_type="investigation", source_authority="official_safety")
# ---------------------------------------------------------------------------


def format_investigation_header(rec: dict[str, Any]) -> str:
    """Format Investigation contextual header per Section 4.2."""
    action_num = rec["action_number"]
    inv_type = rec.get("inv_type") or "UNKNOWN"
    status = rec.get("status") or "UNKNOWN"
    linked = rec.get("linked_campaign_ids") or []
    linked_str = ", ".join(linked) if linked else "None"
    return (
        f"[INVESTIGATION {action_num} ({inv_type}) | Status: {status} | "
        f"Linked Recall: {linked_str}]"
    )


def chunk_investigation(
    rec: dict[str, Any],
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[ChunkRecord]:
    """Chunk a deduplicated Investigation per Section 4.2 (atomic <= 600 tokens, else 80-token overlap)."""
    action_num = rec["action_number"]
    header = format_investigation_header(rec)

    parts: list[str] = []
    if rec.get("subject"):
        parts.append(f"Subject: {rec['subject']}")
    if rec.get("summary"):
        parts.append(rec["summary"])
    body = "\n".join(parts).strip() or f"NHTSA Investigation {action_num}."

    common = dict(
        doc_type="investigation",
        source_authority=get_source_authority("investigation"),
        source_id=action_num,
        parent_id=action_num,
        makes=list(rec.get("makes") or []),
        models=list(rec.get("models") or []),
        years=list(rec.get("years") or []),
        vehicle_keys=list(rec.get("affected_vehicle_keys") or []),
        component_l1s=list(rec.get("component_l1s") or []),
        component_ids=list(rec.get("component_ids") or []),
        campaign_ids=list(rec.get("linked_campaign_ids") or []),
        event_date=rec.get("open_date_int"),
        source_url=None,
    )

    full_dense = _join_dense(header, body)
    full_tokens = estimate_tokens(full_dense)
    if full_tokens <= max_tokens:
        return [
            ChunkRecord(
                chunk_index=0,
                chunk_kind="atomic",
                header=header,
                body=body,
                text_dense=full_dense,
                token_estimate=full_tokens,
                **common,
            )
        ]

    windows = chunk_by_sentence_overlap(
        body,
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
        header_tokens=estimate_tokens(header),
    )
    chunks: list[ChunkRecord] = []
    for idx, win_body in enumerate(windows):
        win_dense = _join_dense(header, win_body)
        chunks.append(
            ChunkRecord(
                chunk_index=idx,
                chunk_kind="window",
                header=header,
                body=win_body,
                text_dense=win_dense,
                token_estimate=estimate_tokens(win_dense),
                **common,
            )
        )
    return chunks


# ---------------------------------------------------------------------------
# 5. DTC Chunker (doc_type="dtc", source_authority="diagnostic_ref")
# ---------------------------------------------------------------------------


def _extract_en_strings(items: Any) -> list[str]:
    """Normalize OBDex list fields which may contain strings or ``{'en': ...}`` dicts."""
    if not items:
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict):
            en = item.get("en")
            if isinstance(en, str) and en.strip():
                out.append(en.strip())
    return out


def format_dtc_header(
    code: str,
    system: str,
    subsystem: str,
    mapped_component_l1s: Sequence[str] | None = None,
) -> str:
    """Format DTC contextual header per Section 4.2."""
    comp_str = _format_list_preview(mapped_component_l1s or [], limit=3)
    return f"[DTC {code} | {system} / {subsystem} | Mapped Component: {comp_str}]"


def chunk_dtc(
    rec: dict[str, Any],
    *,
    mapped_component_l1s: Sequence[str] | None = None,
    mapped_component_ids: Sequence[str] | None = None,
) -> list[ChunkRecord]:
    """Emit 1 atomic diagnostic card per OBD-II DTC code using OBDex ``.en`` fields."""
    code = (rec.get("code") or "").strip().upper()
    tax = derive_dtc_taxonomy(code)
    system = tax.system if tax else "Unknown"
    subsystem = tax.subsystem if tax else "Unknown"

    comp_l1s = list(mapped_component_l1s or [])
    comp_ids = list(mapped_component_ids or [])
    header = format_dtc_header(code, system, subsystem, comp_l1s)

    lines: list[str] = []
    if rec.get("title_en"):
        lines.append(f"Title: {rec['title_en']}")
    if rec.get("description_en"):
        lines.append(f"Description: {rec['description_en']}")

    affected = _extract_en_strings(rec.get("affected_components"))
    if affected:
        lines.append(f"Affected Components: {', '.join(affected)}")

    symptoms = _extract_en_strings(rec.get("symptoms"))
    if symptoms:
        lines.append(f"Symptoms: {', '.join(symptoms)}")

    causes = _extract_en_strings(rec.get("common_causes"))
    if causes:
        lines.append(f"Common Causes: {', '.join(causes)}")

    body = "\n".join(lines).strip() or f"OBD-II Diagnostic Trouble Code {code}."
    dense = _join_dense(header, body)

    related = [c.strip().upper() for c in (rec.get("related_codes") or []) if isinstance(c, str) and c.strip()]
    dtc_codes = [code] + [c for c in related if c != code]

    return [
        ChunkRecord(
            doc_type="dtc",
            source_authority=get_source_authority("dtc"),
            source_id=code,
            parent_id=code,
            chunk_index=0,
            chunk_kind="atomic",
            header=header,
            body=body,
            text_dense=dense,
            token_estimate=estimate_tokens(dense),
            component_l1s=comp_l1s,
            component_ids=comp_ids,
            dtc_codes=dtc_codes,
            event_date=None,
            source_url=None,
        )
    ]
