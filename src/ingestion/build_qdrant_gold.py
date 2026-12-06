"""Section 4 Full-Dataset Builder: Bronze -> Silver -> Gold Qdrant Artifacts.

Produces:
- ``data/gold/qdrant/qdrant_points.parquet`` (all 5 document types, 768-dim dense
  vectors + sparse BM25 vectors, deterministic UUIDv5 point IDs, array payloads)
- ``data/gold/qdrant/collection_schema.json``
- ``data/gold/qdrant/pii_redaction_report.json``
- ``data/gold/qdrant/build_summary.json``

Runs automated pre-indexing quality gates (Zero PII Leakage Gate & Qdrant
Free-Tier RAM Budget Gate) before finalizing the build.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ingestion.canonicalizer import canonicalize_campaign_id
from ingestion.chunking import (
    ChunkRecord,
    chunk_complaint,
    chunk_dtc,
    chunk_investigation,
    chunk_recall,
    chunk_tsb,
)
from ingestion.config import (
    DEFAULT_RAWDATA_DIR,
    EmbeddingConfig,
    PROJECT_ROOT,
)
from ingestion.dedup import (
    deduplicate_complaints,
    deduplicate_investigations,
    deduplicate_recalls,
    deduplicate_tsbs,
)
from ingestion.parsers import (
    parse_complaints,
    parse_investigations,
    parse_obdex_dtcs,
    parse_recalls,
    parse_tsbs,
)
from ingestion.qdrant_collection import emit_collection_schema
from ingestion.text_cleaning import (
    audit_zero_pii_leakage,
    clean_and_redact_text,
    clean_complaint_records,
    emit_pii_redaction_report,
)
from ingestion.vectorization import (
    build_qdrant_points,
    estimate_qdrant_ram_mb,
    filter_complaints_for_qdrant,
    write_qdrant_points_parquet,
)

DEFAULT_QDRANT_GOLD_DIR = PROJECT_ROOT / "data" / "gold" / "qdrant"
_URL_RE = re.compile(r"https?://[^\s)]+")


def _load_dot_recall_enrichment(csv_path: Path) -> dict[str, dict[str, Any]]:
    """Load DOT Open Data recalls CSV keyed by canonical ``campaign_id``."""
    if not csv_path.is_file():
        return {}
    enrichment: dict[str, dict[str, Any]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            camp = canonicalize_campaign_id(row.get("NHTSA ID"))
            if camp is None:
                continue
            raw_link = (row.get("Recall Link") or "").strip()
            url_match = _URL_RE.search(raw_link)
            recall_link = url_match.group(0) if url_match else (raw_link or None)
            subject = (row.get("Subject") or "").strip() or None
            comp_rate_raw = (row.get("Completion Rate % (Blank - Not Reported)") or "").strip()
            comp_rate = None
            if comp_rate_raw:
                try:
                    comp_rate = float(comp_rate_raw)
                except ValueError:
                    comp_rate = None
            enrichment[camp.campaign_id] = {
                "subject": subject,
                "recall_link": recall_link,
                "completion_rate_pct": comp_rate,
            }
    return enrichment


def build_qdrant_gold_artifacts(
    *,
    rawdata_dir: Path = DEFAULT_RAWDATA_DIR,
    output_dir: Path = DEFAULT_QDRANT_GOLD_DIR,
    embedding_config: EmbeddingConfig | None = None,
    compute_vectors: bool = True,
) -> dict[str, Any]:
    """Build all Section 4 Gold artifacts for the full dataset in ``rawdata_dir``."""
    t0 = time.perf_counter()
    rawdata_dir = Path(rawdata_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    cfg = embedding_config or EmbeddingConfig()

    chunks: list[ChunkRecord] = []
    meta_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    stage_counts: dict[str, Any] = {}

    # 1. Recalls (+ DOT CSV enrichment)
    print("[1/6] Parsing, enriching, deduplicating & chunking Recalls...", flush=True)
    dot_enrich = _load_dot_recall_enrichment(
        rawdata_dir / "recalls" / "dot_recalls_6axg_epim.csv"
    )
    rcl_rows, rcl_parse = parse_recalls(
        rawdata_dir / "recalls" / "FLAT_RCL_POST_2010.zip", apply_scope_filter=True
    )
    rcl_dedup, rcl_ded_stats = deduplicate_recalls(rcl_rows)
    rcl_chunks_count = 0
    for rec in rcl_dedup:
        if extra := dot_enrich.get(rec["campaign_id"]):
            rec["subject"] = extra["subject"]
            rec["recall_link"] = extra["recall_link"]
            rec["completion_rate_pct"] = extra["completion_rate_pct"]
        meta_by_key[("recall", rec["campaign_id"])] = rec
        ch = chunk_recall(rec)
        chunks.extend(ch)
        rcl_chunks_count += len(ch)
    stage_counts["recalls"] = {
        "raw_rows_read": rcl_parse.total_rows_read,
        "in_scope_rows": rcl_parse.rows_kept,
        "deduplicated_campaigns": rcl_ded_stats.output_records,
        "chunks": rcl_chunks_count,
    }
    print(f"      -> {rcl_ded_stats.output_records:,} campaigns -> {rcl_chunks_count:,} chunks", flush=True)

    # 2. Complaints (2020-2024 + 2025-2026 -> dedup -> volume filter -> 2-stage PII redaction)
    print("[2/6] Parsing, deduplicating, filtering & PII-redacting Complaints (2020-2026)...", flush=True)
    cmpl_files = [
        rawdata_dir / "complaints" / "COMPLAINTS_RECEIVED_2020-2024.zip",
        rawdata_dir / "complaints" / "COMPLAINTS_RECEIVED_2025-2026.zip",
    ]
    all_cmpl_rows: list[dict[str, Any]] = []
    cmpl_raw_read = 0
    for fpath in cmpl_files:
        if fpath.is_file():
            rows, st = parse_complaints(fpath, apply_scope_filter=True)
            cmpl_raw_read += st.total_rows_read
            all_cmpl_rows.extend(rows)

    cmpl_dedup, cmpl_ded_stats = deduplicate_complaints(all_cmpl_rows)
    cmpl_qdrant = filter_complaints_for_qdrant(cmpl_dedup)
    cmpl_clean, pii_report = clean_complaint_records(cmpl_qdrant, ner_backend="auto")
    pii_report_path = emit_pii_redaction_report(
        pii_report, output_dir / "pii_redaction_report.json"
    )
    cmpl_chunks_count = 0
    for rec in cmpl_clean:
        ch = chunk_complaint(rec)
        chunks.extend(ch)
        cmpl_chunks_count += len(ch)
    stage_counts["complaints"] = {
        "raw_rows_read": cmpl_raw_read,
        "in_scope_rows": len(all_cmpl_rows),
        "deduplicated_odinos_2020_2026": cmpl_ded_stats.output_records,
        "qdrant_volume_filtered_odinos": len(cmpl_qdrant),
        "chunks": cmpl_chunks_count,
        "pii_redacted_narratives": pii_report.narratives_with_redactions,
        "pii_counts": pii_report.counts_by_entity,
    }
    print(
        f"      -> {cmpl_ded_stats.output_records:,} total ODINOs -> {len(cmpl_qdrant):,} Qdrant-window ODINOs -> {cmpl_chunks_count:,} chunks "
        f"(PII redacted: {pii_report.narratives_with_redactions:,})",
        flush=True,
    )

    # 3. TSBs (2015-2019 + 2020-2024 + 2025-2026 -> dedup -> conditional smart casing)
    print("[3/6] Parsing, deduplicating & chunking TSBs (2015-2026)...", flush=True)
    tsb_files = [
        rawdata_dir / "tsbs" / "TSBS_RECEIVED_2015-2019.zip",
        rawdata_dir / "tsbs" / "TSBS_RECEIVED_2020-2024.zip",
        rawdata_dir / "tsbs" / "TSBS_RECEIVED_2025-2026.zip",
    ]
    all_tsb_rows: list[dict[str, Any]] = []
    tsb_raw_read = 0
    for fpath in tsb_files:
        if fpath.is_file():
            rows, st = parse_tsbs(fpath, apply_scope_filter=True)
            tsb_raw_read += st.total_rows_read
            all_tsb_rows.extend(rows)

    tsb_dedup, tsb_ded_stats = deduplicate_tsbs(all_tsb_rows)
    tsb_chunks_count = 0
    for rec in tsb_dedup:
        if rec.get("summary"):
            rec["summary"], _, _, _ = clean_and_redact_text(
                rec["summary"], apply_smart_casing=True, apply_pii_redaction=False
            )
        meta_by_key[("tsb", rec["nhtsa_id"])] = rec
        ch = chunk_tsb(rec)
        chunks.extend(ch)
        tsb_chunks_count += len(ch)
    stage_counts["tsbs"] = {
        "raw_rows_read": tsb_raw_read,
        "in_scope_rows": len(all_tsb_rows),
        "deduplicated_tsbs": tsb_ded_stats.output_records,
        "fan_in_ratio": tsb_ded_stats.fan_in_ratio,
        "chunks": tsb_chunks_count,
    }
    print(
        f"      -> {tsb_ded_stats.output_records:,} TSBs ({tsb_ded_stats.fan_in_ratio}x fan-in) -> {tsb_chunks_count:,} chunks",
        flush=True,
    )

    # 4. Investigations (FLAT_INV.zip -> dedup -> conditional smart casing)
    print("[4/6] Parsing, deduplicating & chunking Investigations...", flush=True)
    inv_rows, inv_parse = parse_investigations(
        rawdata_dir / "investigations" / "FLAT_INV.zip", apply_scope_filter=True
    )
    inv_dedup, inv_ded_stats = deduplicate_investigations(inv_rows)
    inv_chunks_count = 0
    for rec in inv_dedup:
        if rec.get("summary"):
            rec["summary"], _, _, _ = clean_and_redact_text(
                rec["summary"], apply_smart_casing=True, apply_pii_redaction=False
            )
        ch = chunk_investigation(rec)
        chunks.extend(ch)
        inv_chunks_count += len(ch)
    stage_counts["investigations"] = {
        "raw_rows_read": inv_parse.total_rows_read,
        "in_scope_rows": inv_parse.rows_kept,
        "deduplicated_actions": inv_ded_stats.output_records,
        "chunks": inv_chunks_count,
    }
    print(f"      -> {inv_ded_stats.output_records:,} actions -> {inv_chunks_count:,} chunks", flush=True)

    # 5. OBD-II DTCs (all 9,533 OBDex generic codes)
    print("[5/6] Parsing & chunking OBD-II DTCs (OBDex)...", flush=True)
    dtc_rows, dtc_parse = parse_obdex_dtcs(
        rawdata_dir / "dtc" / "obdex_generic.min.json"
    )
    dtc_chunks_count = 0
    for rec in dtc_rows:
        ch = chunk_dtc(rec)
        chunks.extend(ch)
        dtc_chunks_count += len(ch)
    stage_counts["dtc"] = {
        "total_codes": dtc_parse.rows_kept,
        "chunks": dtc_chunks_count,
    }
    print(f"      -> {dtc_parse.rows_kept:,} DTCs -> {dtc_chunks_count:,} cards", flush=True)

    # 6. Dual-Vector Embedding (Dense + Sparse BM25), Quality Gates & Parquet Export
    print(
        f"[6/6] Vectorizing {len(chunks):,} total chunks "
        f"(dense={cfg.dense_provider}:{cfg.dense_model}, sparse={cfg.sparse_provider}:{cfg.sparse_model})...",
        flush=True,
    )
    t_vec = time.perf_counter()
    points = build_qdrant_points(
        chunks,
        source_meta_by_key=meta_by_key,
        embedding_config=cfg,
        compute_vectors=compute_vectors,
    )
    vec_elapsed = round(time.perf_counter() - t_vec, 2)
    print(f"      -> Vectorization completed in {vec_elapsed}s", flush=True)

    # Pre-indexing Quality Gate 1: Zero PII Leakage on complaint points
    complaint_pts = [p for p in points if p["doc_type"] == "complaint"]
    pii_leaks = audit_zero_pii_leakage(
        text
        for p in complaint_pts
        for text in (p["text"], p["text_dense"], p["text_sparse"])
    )
    if pii_leaks:
        raise RuntimeError(f"Zero-PII-Leakage Gate FAILED: {pii_leaks}")

    # Pre-indexing Quality Gate 3: Free-Tier RAM Budget
    ram_est = estimate_qdrant_ram_mb(
        len(points), dense_dim=cfg.dense_dim, quantized_int8=True
    )
    if not ram_est.within_free_tier_budget:
        raise RuntimeError(
            f"Qdrant Free-Tier RAM Gate FAILED: estimated {ram_est.total_mb} MB > 750 MB"
        )

    # Persist artifacts
    parquet_path = write_qdrant_points_parquet(
        points, output_dir / "qdrant_points.parquet"
    )
    schema_path = emit_collection_schema(
        output_dir / "collection_schema.json", dense_dim=cfg.dense_dim
    )

    doc_type_counts = dict(Counter(p["doc_type"] for p in points))
    total_elapsed = round(time.perf_counter() - t0, 2)

    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_seconds": total_elapsed,
        "vectorization_seconds": vec_elapsed,
        "embedding_config": {
            "dense_provider": cfg.dense_provider,
            "dense_model": cfg.dense_model,
            "dense_dim": cfg.dense_dim,
            "sparse_provider": cfg.sparse_provider,
            "sparse_model": cfg.sparse_model,
            "batch_size": cfg.batch_size,
        },
        "total_points": len(points),
        "points_by_doc_type": doc_type_counts,
        "stage_counts": stage_counts,
        "quality_gates": {
            "zero_pii_leakage_passed": len(pii_leaks) == 0,
            "pii_leaks": pii_leaks,
            "ram_estimate_mb": ram_est.total_mb,
            "dense_mb": ram_est.dense_mb,
            "sparse_mb": ram_est.sparse_mb,
            "payload_and_hnsw_mb": ram_est.payload_and_hnsw_mb,
            "within_free_tier_budget": ram_est.within_free_tier_budget,
        },
        "artifacts": {
            "qdrant_points_parquet": str(parquet_path),
            "qdrant_points_bytes": parquet_path.stat().st_size,
            "collection_schema_json": str(schema_path),
            "pii_redaction_report_json": str(pii_report_path),
        },
    }
    summary_path = output_dir / "build_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"DONE in {total_elapsed}s: {len(points):,} points written to {parquet_path} "
        f"({parquet_path.stat().st_size / (1024 * 1024):.1f} MB Parquet; est. Qdrant RAM {ram_est.total_mb} MB)",
        flush=True,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Section 4 Qdrant Gold artifacts.")
    parser.add_argument("--rawdata-dir", type=Path, default=DEFAULT_RAWDATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_QDRANT_GOLD_DIR)
    parser.add_argument("--dense-provider", default="fastembed", choices=["fastembed", "gemini", "mock"])
    parser.add_argument("--sparse-provider", default="fastembed", choices=["fastembed", "lexical"])
    parser.add_argument("--batch-size", type=int, default=128)
    args = parser.parse_args()

    if args.dense_provider == "gemini":
        cfg = EmbeddingConfig.for_gemini_deployment(
            sparse_provider=args.sparse_provider, batch_size=args.batch_size
        )
    else:
        cfg = EmbeddingConfig(
            dense_provider=args.dense_provider,
            sparse_provider=args.sparse_provider,
            batch_size=args.batch_size,
        )

    build_qdrant_gold_artifacts(
        rawdata_dir=args.rawdata_dir,
        output_dir=args.output_dir,
        embedding_config=cfg,
    )


if __name__ == "__main__":
    main()
