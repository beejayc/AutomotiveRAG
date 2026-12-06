# TSBs (Manufacturer Communications) Dataset Skeleton & Schema Specification

> **Source Folder:** `dataset/rawdata/tsbs/`  
> **Pipeline Stage:** Bronze → Silver → Gold (Qdrant Hybrid Search & Neo4j Knowledge Graph)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)

---

## 1. Files in `dataset/rawdata/tsbs/`

| File | Role | Format | Ingested? | Key Notes |
|---|---|---|---|---|
| `TSBS_RECEIVED_2015-2019.zip` | **Primary TSB Archive (2015–2019 Received)** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **14 cols** (`TSBS_RECEIVED_2015-2019.txt`, 876 MB uncompressed / 31.4 MB zip) | **Yes (Core — Unioned)** | 5-year chunk by NHTSA receipt date. Contains MY 2018–2020 bulletins received in 2015–2019; must filter `YEARTXT` in `2018–2026` (drop `9999`) and 8 target OEMs. |
| `TSBS_RECEIVED_2020-2024.zip` | **Primary TSB Archive (2020–2024 Received)** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **14 cols** (`TSBS_RECEIVED_2020-2024.txt`, 859 MB uncompressed / 30.3 MB zip) | **Yes (Core — Unioned)** | 5-year chunk by NHTSA receipt date. Same 14-column May 2024 / Sep 2026 unified schema; unioned with 2015–2019 and 2025–2026 before fan-in dedup. |
| `TSBS_RECEIVED_2025-2026.zip` | **Primary TSB Archive (2025–2026 Received)** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **14 cols** (`TSBS_RECEIVED_2025-2026.txt`, 451 MB uncompressed / 13.0 MB zip) | **Yes (Core — Unioned)** | Most recent receipt window; includes expanded 4,000-char `Summary` (populated since June 26, 2024) and newer fields (`Communication Type`, `MFR Internal Campaign ID/Software Version`). |
| `TSBS.txt` | **Official NHTSA Schema Spec** *(renamed `MfrComms.txt` in NHTSA changelog)* | Plain text (6 KB) | **No (Reference)** | Documents all 14 field positions, types, valid `Communication Type` values, and schema change log (updated Sep 15, 2026). Archived in Bronze for provenance. |
| `manifest.json` | **Download Provenance** | JSON (1.4 KB) | **Metadata Only** | Stores `source_url`, `downloaded_at`, `sha256`, `byte_size`, and `verified` flag for all 4 downloaded files. |
| `MFR_COMMS_RECEIVED_*.zip` *(Not downloaded / Excluded)* | **Lossy NHTSA CSV Companion** | CSV, **5 cols** | **No (Explicitly Excluded)** | Drops dates (`Date Added to File`, `Mfr Communication Date`), `NHTSA Components`, `Communication Type`, `MFR Internal Campaign ID/Software Version`, and OEM component taxonomy. Also note `FLAT_TSBS.zip` does not exist (HTTP 404). |

---

## 2. Database Schema Diagram (Tables, Primary Keys & Relationships)

### 2.1 Bronze / Staging Source Table (Unioned 14-Column Flat File)

All three `TSBS_RECEIVED_*.zip` archives share the exact same 14-column headerless TSV layout and are unioned into a single Bronze staging table `TSBS_RECEIVED`. Because NHTSA emits the Cartesian product of `(TSB × Product × Component)`, raw rows exhibit a **34.65x fan-out** per unique `NHTSA ID Number`. Pre-dedup filtering drops `YEARTXT = '9999'` / blank years and enforces the PoC scope (`2018–2026`, 8 target OEMs).

```mermaid
erDiagram
    TSBS_RECEIVED {
        bigint RECORD_SEQ PK "Synthetic ingestion row ID (1 row per TSB x Product x Component; 34.65x fan-out)"
        varchar NHTSA_ID_NUMBER FK "Col 1: NUMBER(9) - True TSB key (100% 1:1 with Doc ID, Summary, Comm Type)"
        varchar REPL_BULLETIN_NO "Col 2: CHAR(16) - Replacement Service Bulletin Number (deprecated May 2024)"
        varchar DATE_ADDED "Col 3: DATE(YYYYMMDD) - Date Added to File (used for deterministic PDF URL {YYYY})"
        varchar TSB_DOC_ID "Col 4: CHAR(128) - OEM TSB/Document ID (e.g. TSB_ELE352_R2)"
        varchar MFR_COMM_DATE "Col 5: DATE(YYYYMMDD) - Mfr Communication Date"
        varchar MFR_CAMPAIGN_SW_ID "Col 6: CHAR(128) - Mfr Internal Campaign ID / Software Version (e.g. SA582)"
        varchar COMM_TYPE "Col 7: CHAR(40) - Communication Type (Service Bulletin / Service Campaign / OTA / ...)"
        varchar MAKETXT "Col 8: CHAR(128) - Vehicle Make (no MFR_NAME col; 14.8% of TSBs span multiple Makes)"
        varchar MODELTXT "Col 9: CHAR(256) - Vehicle Model"
        varchar YEARTXT "Col 10: CHAR(4) - Model Year (FILTER: drop 9999 / blank; keep 2018-2026)"
        varchar NHTSA_COMPONENTS "Col 11: CHAR(256) - Up to 5 comma-separated NHTSA Component hierarchies (L1:L2)"
        varchar MFR_COMP_SYSTEM "Col 12: CHAR(516) - Manufacturer top-level component system"
        varchar MFR_COMP_SUBSYSTEM "Col 13: CHAR(516) - Manufacturer component subsystem"
        text SUMMARY "Col 14: CHAR(4000) - Concise technical summary of bulletin and repair"
    }
```

### 2.2 Silver / Gold Canonical Tables (Graph + Vector Store)

```mermaid
erDiagram
    NODES_TSB {
        varchar nhtsa_id PK "Canonical NHTSA ID Number (e.g. 11011232)"
        varchar tsb_doc_id "OEM TSB/Document ID (e.g. TSB_ELE352_R2)"
        varchar comm_type "Communication Type (Service Bulletin, OTA, Emissions, ...)"
        date date_added "Parsed from DATE_ADDED (YYYY-MM-DD)"
        date mfr_comm_date "Parsed from MFR_COMM_DATE (YYYY-MM-DD)"
        varchar mfr_campaign_sw_id "OEM Internal Campaign ID / Software Version"
        varchar pdf_url "Deterministic: https://static.nhtsa.gov/odi/tsbs/{YYYY}/MC-{NHTSA_ID}-0001.pdf"
        text summary_short "Cleaned concise summary for Graph node display"
        varchar_array affected_vehicle_keys "Aggregated MAKE|MODEL|YEAR[] (exploded to EDGES_TSB_VEHICLE)"
        varchar_array makes "Aggregated canonical OEMs[] (multi-make support)"
        varchar_array models "Aggregated canonical Models[]"
        int_array years "Aggregated Model Years[]"
        varchar_array component_ids "Aggregated canonical component_ids[] (exploded to EDGES_TSB_COMPONENT)"
    }

    NODES_VEHICLE {
        varchar vehicle_key PK "MAKE|MODEL|YEAR (e.g. KIA|SORENTO HYBRID|2024)"
        varchar make "Canonical OEM"
        varchar model "Canonical Model"
        int year "Model Year (2018-2026)"
    }

    NODES_COMPONENT {
        varchar component_id PK "L1 or L1__L2"
        varchar name_canonical "Normalized Component Name"
        varchar l1_category "Top-level System"
        varchar l2_subcategory "Nullable Sub-system"
    }

    EDGES_TSB_VEHICLE {
        varchar nhtsa_id PK,FK "-> NODES_TSB.nhtsa_id"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE.vehicle_key"
    }

    EDGES_TSB_COMPONENT {
        varchar nhtsa_id PK,FK "-> NODES_TSB.nhtsa_id"
        varchar component_id PK,FK "-> NODES_COMPONENT.component_id"
    }

    QDRANT_TSB_POINTS {
        uuid point_id PK "uuid5(DNS, tsb:{nhtsa_id}:{chunk_idx})"
        varchar parent_id FK "-> NODES_TSB.nhtsa_id"
        varchar doc_type "Constant: tsb"
        varchar source_authority "Constant: dealer_bulletin"
        varchar_array makes "Indexed keyword[] (supports multi-make TSBs)"
        varchar_array models "Indexed keyword[]"
        int_array years "Indexed integer[]"
        varchar_array vehicle_keys "Indexed keyword[] (shared with Graph & vPIC)"
        varchar_array component_l1s "Indexed keyword[]"
        varchar_array component_ids "Indexed keyword[] (shared with Graph)"
        int event_date "YYYYMMDD sort key (from MFR_COMM_DATE / DATE_ADDED)"
        varchar source_url "Deterministic NHTSA PDF URL"
        text text_dense "Contextual header + cleaned Summary"
        text text_sparse "Header + NHTSA_ID, TSB/Doc ID, MFR Campaign/SW ID for BM25"
    }

    NODES_TSB ||--o{ EDGES_TSB_VEHICLE : "APPLIES_TO"
    NODES_VEHICLE ||--o{ EDGES_TSB_VEHICLE : "APPLIED_BY"
    NODES_TSB ||--o{ EDGES_TSB_COMPONENT : "ADDRESSES_COMPONENT"
    NODES_COMPONENT ||--o{ EDGES_TSB_COMPONENT : "ADDRESSED_BY"
    NODES_TSB ||--|{ QDRANT_TSB_POINTS : "CHUNKS (99.2% atomic 1-chunk)"
```

---

## 3. Joins Applied Between Tables

| # | Left Table | Right Table | Join Type | Join Condition / Key Normalization | Purpose |
|---|---|---|---|---|---|
| **J1** | `TSBS_RECEIVED` *(unioned 2015–2026, filtered `YEARTXT != '9999'` & in-scope OEMs/MYs)* | `NODES_TSB` *(Silver Fan-In Dedup)* | `GROUP BY` *(fan-in aggregation)* | `TRIM(NHTSA_ID_NUMBER)` → `nhtsa_id` | Eliminates **34.65x Cartesian fan-out** (`NHTSA ID Number` is 100% 1:1 with `TSB/Document ID`, `Summary`, and `Communication Type`); aggregates `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`, and `component_ids[]`, yielding ~15k–30k deduplicated bulletins. |
| **J2** | `NODES_TSB` | `NODES_VEHICLE` *(via `EDGES_TSB_VEHICLE`)* | `INNER JOIN` *(explode `affected_vehicle_keys[]`)* | `e.nhtsa_id = t.nhtsa_id` AND `e.vehicle_key = v.vehicle_key` (`"{MAKE}\|{MODEL}\|{YEAR}"`) | Builds `(TSB)-[:APPLIES_TO]->(Vehicle)` graph edges and aligns TSBs with EPA specs, Recalls, Complaints, and runtime vPIC VIN decoding. |
| **J3** | `NODES_TSB` | `NODES_COMPONENT` *(via `EDGES_TSB_COMPONENT`)* | `INNER JOIN` *(explode `component_ids[]`)* | `e.nhtsa_id = t.nhtsa_id` AND `e.component_id = c.component_id` | Builds `(TSB)-[:ADDRESSES_COMPONENT]->(Component)` graph edges (splitting comma-separated `NHTSA Components` and normalizing `L1:L2` → `component_id`). |
| **J4** | `QDRANT_TSB_POINTS` | `NODES_TSB` | Logical FK (`parent_id`) | `q.parent_id = t.nhtsa_id` *(plus array alignment on `vehicle_keys[]` and `component_ids[]`)* | Guarantees 1-to-1 referential integrity between Qdrant hybrid search hits and Neo4j `:TSB` nodes (enforced in §7 Cross-Store Referential Integrity Gate). |

---

## 4. What Information Is Extracted (Field-to-Purpose Mapping)

1. **Identity, Provenance & Deterministic PDF Citation**
   - `NHTSA ID Number` (Col 1) → canonical primary key `nhtsa_id` (`NODES_TSB.nhtsa_id`, `QDRANT_TSB_POINTS.parent_id`, and `uuid5` point ID seed).
   - **Deterministic PDF URL:** Constructed directly without an external lookup table as `https://static.nhtsa.gov/odi/tsbs/{YYYY}/MC-{NHTSA_ID}-0001.pdf` (using the 4-digit year from `Date Added to File` / NHTSA receipt year) and stored in `NODES_TSB.pdf_url` and `QDRANT_TSB_POINTS.source_url` for clickable UI citations.
   - `TSB/Document ID` (Col 4) and `Mfr Internal Campaign ID/Software Version` (Col 6) → stored on `NODES_TSB` and injected verbatim into `QDRANT_TSB_POINTS.text_sparse`.
   - `Replacement Service Bulletin Number` (Col 2) → deprecated by NHTSA in May 2024 (retained in Bronze only; not required in Gold).
2. **Vehicle & Multi-Make Scope (Pre-Dedup Filtering)**
   - **No `MFR_NAME` column:** Unlike Recalls, TSBs have no separate filing manufacturer column; OEM identity is derived from `Make` (Col 8) via the shared §3.3 canonicalizer.
   - **Multi-Make Handling:** **14.8% of TSBs span multiple Makes** (e.g., shared GM/Ford/Hyundai-Kia platforms). Therefore `makes[]`, `models[]`, `years[]`, and `vehicle_keys[]` are stored as indexed arrays in Qdrant and exploded into `EDGES_TSB_VEHICLE` in Neo4j rather than forcing a single scalar make.
   - **Pre-Dedup Scope Filter:** Drop `YEARTXT == '9999'` and blank years; restrict to MY `2018–2026` and the 8 target OEMs (`TOYOTA`, `HONDA`, `FORD`, `CHEVROLET`, `TESLA`, `HYUNDAI`, `KIA`, `SUBARU`).
3. **Component Taxonomy**
   - `NHTSA Components` (Col 11) → contains up to 5 comma-separated NHTSA component strings (`L1:L2:...`); split on commas, normalized via §3.3 into `l1_category` / `l2_subcategory` / `component_id`, and aggregated into `component_ids[]` and `component_l1s[]`.
   - `Mfr Component System` (Col 12) & `Mfr Component Subsystem` (Col 13) → optional OEM-specific taxonomy metadata (e.g., `ELE`), preserved for reference/enrichment where populated.
4. **Communication Classification & Dates**
   - `Communication Type` (Col 7) → distinguishes `Service Bulletin / Repair Instructions`, `Service Campaign`, `Warranty Program / Extension`, `Over The Air`, `Emissions`, and `Other`; included in the contextual header and `:TSB` node properties.
   - `Date Added to File` (Col 3) and `Mfr Communication Date` (Col 5) → parsed from `YYYYMMDD` into ISO dates (`date_added`, `mfr_comm_date`) and integer `event_date` (`YYYYMMDD`) for Qdrant recency filtering.
5. **Grounded Natural-Language Content & Dual-Vector Enrichment (Qdrant)**
   - **Chunking Rule (`doc_type = "tsb"`, `source_authority = "dealer_bulletin"`):** **1 atomic chunk** per `NHTSA ID Number` (**99.2% ≤ 600 tokens**). For the 0.8% exceeding 600 tokens (up to 4,000 chars since June 26, 2024), apply sentence-boundary splitting with 80-token overlap and repeated contextual header:
     `[TSB #{nhtsa_id} | Doc {tsb_doc_id} | {comm_type} | {makes} {models} ({year_range}) | {component_l1s}]`
   - **Conditional Smart Casing:** Applied to `Summary` (Col 14) only when `uppercase_alpha_ratio > 0.80`, preserving automotive acronyms (`ABS`, `ADAS`, `OTA`, `VIN`, etc.).
   - **BM25 Exact-Token Enrichment (`text_sparse`):** Explicitly appends exact identifier tokens — `NHTSA ID Number`, `TSB/Document ID`, and `Mfr Internal Campaign ID/Software Version` — so mechanics/owners searching by OEM bulletin number (e.g., `TSB_ELE352_R2` or `SA582`) get exact sparse matches.
