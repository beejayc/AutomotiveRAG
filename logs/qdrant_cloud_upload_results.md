# Qdrant Cloud Upload & Live Hybrid Search Verification Log

- **Timestamp:** 2026-12-05 09:28 EST
- **Collection:** `automotive_safety_v1` (Unified Collection — all 5 document types)
- **Source Parquet:** [qdrant_points.parquet](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/data/gold/qdrant/qdrant_points.parquet) (`126,704` points, `448.0 MB`)
- **Collection Schema:** [collection_schema.json](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/data/gold/qdrant/collection_schema.json) (`768`-dim Cosine dense + `int8` scalar quantization + `Qdrant/bm25` IDF sparse + 15 payload indexes)
- **Uploader CLI:** [upload_qdrant.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/ingestion/upload_qdrant.py)

---

## 1. Smoke Test (`--limit 100`)

- **Command:** `uv run python -m ingestion.upload_qdrant --limit 100 --batch-size 100`
- **Duration:** `2.97s`
- **Verified State:** `status=green`, `points_count=100`, `indexed_vectors=100`, **15 / 15 payload indexes** active.

---

## 2. Full Upload (`126,704` Points)

- **Command:** `uv run python -m ingestion.upload_qdrant --batch-size 256`
- **Duration:** `360.23s` (~6.0 min, average throughput **352 pts/s**, **0 retries**, **0 errors**)

### Server-Side Exact Point Counts (`client.count(..., exact=True)`)

| `doc_type` | `source_authority` | Expected (Parquet) | Verified (Qdrant Cloud) | Match |
|---|---|---:|---:|:---:|
| `recall` | `official_safety` | 1,351 | **1,351** | 100% |
| `complaint` | `owner_report` | 88,998 | **88,998** | 100% |
| `tsb` | `dealer_bulletin` | 26,651 | **26,651** | 100% |
| `investigation` | `official_safety` | 171 | **171** | 100% |
| `dtc` | `diagnostic_ref` | 9,533 | **9,533** | 100% |
| **Total** | | **126,704** | **126,704** | **100%** |

---

## 3. Live Hybrid Search Verification (Dense `BAAI/bge-base-en-v1.5` + Sparse `Qdrant/bm25` + RRF Fusion)

```text
Collection: automotive_safety_v1 | status=yellow (HNSW finalizing) | points_count=126,704 | indexed_vectors=148,464

[Official Safety Recall] query='2022 Ford F-150 rear axle bolt recall remedy'
  score=1.0000 | recall        | official_safety | 25V-512      | [RECALL 25V-512 | FORD F-150 (2023-2025) | POWER TRAIN]
  score=0.6667 | recall        | official_safety | 23V-896      | [RECALL 23V-896 | FORD F-150 (2021-2023) | POWER TRAIN]
  score=0.3056 | recall        | official_safety | 23V-595      | [RECALL 23V-595 | FORD F-250 SD, F-350 SD (2023) | POWER TRAIN]

[Exact DTC Lookup] query='P0301 cylinder 1 misfire'
  score=0.8333 | dtc           | diagnostic_ref  | P0301        | [DTC P0301 | Powertrain / Ignition-Misfire | Mapped Component: Unknown]
  score=0.6000 | dtc           | diagnostic_ref  | P2E59        | [DTC P2E59 | Powertrain / Powertrain-Other | Mapped Component: Unknown]
  score=0.3860 | dtc           | diagnostic_ref  | P039E        | [DTC P039E | Powertrain / Ignition-Misfire | Mapped Component: Unknown]

[Unified Cross-Source Hybrid] query='Honda CR-V forward collision avoidance braking warning'
  score=0.5000 | complaint     | owner_report    | 11680710     | [COMPLAINT #11680710 | 2020 HONDA CR-V | FORWARD COLLISION AVOIDANCE | Crash:N Fire:N]
  score=0.5000 | complaint     | owner_report    | 11616470     | [COMPLAINT #11616470 | 2021 HONDA CR-V | FORWARD COLLISION AVOIDANCE | Crash:N Fire:N]
  score=0.4583 | complaint     | owner_report    | 11581708     | [COMPLAINT #11581708 | 2023 HONDA CR-V | FORWARD COLLISION AVOIDANCE, SERVICE BRAKES | Crash:N Fire:N]
```
