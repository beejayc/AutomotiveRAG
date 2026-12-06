# Recall Dataset Skeleton & Schema Specification

> **Source Folder:** `dataset/rawdata/recalls/`  
> **Pipeline Stage:** Bronze → Silver → Gold (Qdrant Hybrid Search & Neo4j Knowledge Graph)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)

---

## 1. Files in `dataset/rawdata/recalls/`

| File | Role | Format | Ingested? | Key Notes |
|---|---|---|---|---|
| `FLAT_RCL_POST_2010.zip` | **Primary Recall Dataset** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **29 cols** (248,956 rows; 13,809 unique vehicle `CAMPNO`s) | **Yes (Core)** | One row per `(Recall Campaign × Vehicle × Component)`. Must filter `RCLTYPECD == 'V'` before deduplication. |
| `FLAT_RCL_POST_2010.txt` | **Extracted Copy of Primary Zip** | Headerless TSV (`\t`), **29 cols** (314.6 MB) | **Duplicate of Zip** | Uncompressed member of `FLAT_RCL_POST_2010.zip`; pipeline reads from the `.zip` archive directly to keep Bronze immutable. |
| `dot_recalls_6axg_epim.csv` | **Campaign Enrichment** (DOT Open Data) | Headered CSV, **15 cols** (30,515 rows, 100% unique `NHTSA ID`) | **Yes (Left Join)** | One row per campaign (`NHTSA ID`). 100.0% match on vehicle `CAMPNO`s. No Make/Model/Year columns; adds `Subject`, `Completion Rate % (Blank - Not Reported)`, and `Recall Link` *(wrapped as `Go to Recall (https://...)` — extract URL)*. Note trailing space in `'Park Outside Advisory '` header. |
| `FLAT_RCL_Qrtly_Rpts.zip` | **Historical Quarterly Progress** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **13 cols** (77,444 rows; 78.9% vehicle `CAMPNO` coverage) | **Optional (Left Join)** | Quarter-by-quarter remedy counts (`INVOLVED`, `TTLREMEDIED`, `TTLUNREACH`, `TTLREMOVED`) uniquely keyed by `(CAMPNO, RPTNO)`. |
| `RCL.txt` / `RCL_Qtrly_Rpts.txt` | **Official NHTSA Schema Specs** | Plain text | **No (Reference)** | Documents field positions and change log (`RCL.txt` updated May 2025; `RCL_Qtrly_Rpts.txt` updated May 2016). Archived in Bronze for provenance. |
| `manifest.json` | **Download Provenance** | JSON | **Metadata Only** | Stores `source_url`, `filename`, `downloaded_at`, `sha256`, `byte_size`, `verified`. |

---

## 2. Database Schema Diagram (Tables, Primary Keys & Relationships)

### 2.1 Bronze / Staging Source Tables & Enrichment Joins

```mermaid
erDiagram
    FLAT_RCL_POST_2010 {
        bigint RECORD_ID PK "Running sequence ID (100% unique per raw row)"
        varchar CAMPNO FK "9-char NHTSA Campaign ID (e.g. 24V031000)"
        varchar MAKETXT "Vehicle/Equipment Make"
        varchar MODELTXT "Vehicle/Equipment Model"
        varchar YEARTXT "Model Year (drop 9999)"
        varchar MFGCAMPNO "OEM Internal Campaign Number"
        varchar COMPNAME "Component Hierarchy (L1:L2)"
        varchar MFGNAME "Filing Manufacturer (Part 573)"
        varchar BGMAN "Begin Mfg Date (YYYYMMDD)"
        varchar ENDMAN "End Mfg Date (YYYYMMDD)"
        varchar RCLTYPECD "Filter: V = Vehicle only (drops E/C/T)"
        bigint POTAFF "Potential Units Affected"
        varchar ODATE "Owner Notification Date (YYYYMMDD)"
        varchar INFLUENCED_BY "MFR / ODI / OVSC"
        varchar MFGTXT "Vehicle/Equipment Manufacturer"
        varchar RCDATE "Report Received Date (YYYYMMDD)"
        varchar DATEA "Record Creation Date (YYYYMMDD)"
        varchar RPNO "Regulation Part Number"
        varchar FMVSS "Safety Standard Code (CHAR 3)"
        text DESC_DEFECT "Defect Summary (up to 6000 chars)"
        text CONEQUENCE_DEFECT "Consequence Summary (NHTSA spelling, 2000 chars)"
        text CORRECTIVE_ACTION "Official Remedy (up to 6000 chars)"
        text NOTES "Recall Notes (up to 2000 chars)"
        varchar RCL_CMPT_ID "Unique Recalled Component ID"
        varchar MFR_COMP_NAME "OEM Component Name"
        varchar MFR_COMP_DESC "OEM Component Description"
        varchar MFR_COMP_PTNO "OEM Part Number"
        varchar DO_NOT_DRIVE "Consumer Advisory (Yes/No)"
        varchar PARK_OUTSIDE "Consumer Advisory (Yes/No)"
    }

    DOT_RECALLS_6AXG_EPIM {
        varchar NHTSA_ID PK "9-char Campaign ID (joins to CAMPNO)"
        varchar REPORT_RECEIVED_DATE "MM/DD/YYYY"
        varchar RECALL_LINK "Formatted: Go to Recall (https://...)"
        varchar MANUFACTURER "Manufacturer Name"
        varchar SUBJECT "Concise Recall Headline"
        varchar COMPONENT "Primary Component"
        varchar MFR_CAMPAIGN_NUMBER "OEM Campaign Number"
        varchar RECALL_TYPE "Vehicle / Equipment / Tire / Child Seat"
        bigint POTENTIALLY_AFFECTED "Units Affected"
        text RECALL_DESCRIPTION "DOT Defect Description"
        text CONSEQUENCE_SUMMARY "DOT Consequence Summary"
        text CORRECTIVE_ACTION "DOT Remedy Summary"
        varchar PARK_OUTSIDE_ADVISORY "Yes / No (CSV header has trailing space)"
        varchar DO_NOT_DRIVE_ADVISORY "Yes / No"
        float COMPLETION_RATE_PCT "Completion Rate % (Blank - Not Reported)"
    }

    FLAT_RCL_QRTLY_RPTS {
        varchar MFGTXT "Manufacturer Name"
        varchar CAMPNO PK,FK "9-char Campaign ID"
        varchar MFGCAMPNO "OEM Campaign Number"
        varchar RCLSUBJ "Recall Subject"
        varchar ODATE "Owner Notification Begin Date (YYYYMMDD)"
        varchar ODATEEND "Owner Notification End Date (YYYYMMDD)"
        int RPTNO PK "Quarterly Report Sequence Number"
        varchar RPTQTR "Report Quarter (YYYY-Q)"
        bigint INVOLVED "Involved Vehicle Population"
        bigint TTLREMEDIED "Total Vehicles Remedied"
        bigint TTLUNREACH "Total Unreachable"
        bigint TTLREMOVED "Total Removed"
        varchar SUBMDATE "Submission Date (YYYYMMDD)"
    }

    FLAT_RCL_POST_2010 }o--o| DOT_RECALLS_6AXG_EPIM : "LEFT JOIN on CAMPNO = NHTSA_ID"
    FLAT_RCL_POST_2010 }o--o{ FLAT_RCL_QRTLY_RPTS : "LEFT JOIN on CAMPNO (latest RPTNO)"
```

### 2.2 Silver / Gold Canonical Tables (Graph + Vector Store)

```mermaid
erDiagram
    NODES_RECALL {
        varchar campaign_id PK "Canonical ID (e.g. 24V-031)"
        varchar campaign_id_9 UK "9-char NHTSA ID (e.g. 24V031000)"
        varchar mfg_camp_no "OEM Campaign Number"
        date report_date "Parsed from RCDATE"
        bigint units_affected "MAX(POTAFF)"
        varchar influenced_by "MFR / ODI / OVSC"
        boolean do_not_drive "May 2025 Urgent Advisory"
        boolean park_outside "May 2025 Urgent Advisory"
        float completion_rate_pct "From DOT CSV / Qrtly Rpts"
        varchar recall_link "From DOT CSV"
        varchar subject "From DOT CSV"
        text defect_summary "DESC_DEFECT"
        text consequence "CONEQUENCE_DEFECT"
        text remedy "CORRECTIVE_ACTION"
        varchar_array mfr_part_numbers "Aggregated MFR_COMP_PTNO[]"
    }

    NODES_VEHICLE {
        varchar vehicle_key PK "MAKE|MODEL|YEAR (e.g. FORD|F-150|2022)"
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

    NODES_INVESTIGATION {
        varchar action_number PK "e.g. PE24001"
        varchar inv_type "PE / EA / RQ / DP / ..."
        varchar status "OPEN / CLOSED"
        varchar_array linked_campaign_ids "Normalized 24V-031[] (exploded to EDGES_INV_RECALL)"
    }

    EDGES_RECALL_VEHICLE {
        varchar campaign_id PK,FK "-> NODES_RECALL.campaign_id"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE.vehicle_key"
    }

    EDGES_RECALL_COMPONENT {
        varchar campaign_id PK,FK "-> NODES_RECALL.campaign_id"
        varchar component_id PK,FK "-> NODES_COMPONENT.component_id"
    }

    EDGES_INV_RECALL {
        varchar action_number PK,FK "-> NODES_INVESTIGATION.action_number"
        varchar campaign_id PK,FK "-> NODES_RECALL.campaign_id"
    }

    QDRANT_RECALL_POINTS {
        uuid point_id PK "uuid5(DNS, recall:{campaign_id}:{chunk_idx})"
        varchar parent_id FK "-> NODES_RECALL.campaign_id"
        varchar source_id "Canonical campaign_id"
        varchar doc_type "Constant: recall (indexed)"
        varchar source_authority "Constant: official_safety (indexed)"
        varchar_array makes "Indexed keyword[]"
        varchar_array models "Indexed keyword[]"
        int_array years "Indexed integer[]"
        varchar_array vehicle_keys "Indexed keyword[]"
        varchar_array component_l1s "Indexed keyword[]"
        varchar_array component_ids "Indexed keyword[]"
        varchar_array campaign_ids "Indexed keyword[]"
        boolean do_not_drive "Indexed bool"
        boolean park_outside "Indexed bool"
        int event_date "YYYYMMDD sort key from RCDATE (indexed)"
        varchar source_url "Extracted NHTSA recall_link URL"
        text text "Grounded passage returned to LLM/UI"
        text text_dense "Header + natural language chunk"
        text text_sparse "Header + IDs/part numbers/FMVSS for BM25"
    }

    NODES_RECALL ||--o{ EDGES_RECALL_VEHICLE : "AFFECTS"
    NODES_VEHICLE ||--o{ EDGES_RECALL_VEHICLE : "AFFECTED_BY"
    NODES_RECALL ||--o{ EDGES_RECALL_COMPONENT : "TARGETS_COMPONENT"
    NODES_COMPONENT ||--o{ EDGES_RECALL_COMPONENT : "TARGETED_BY"
    NODES_INVESTIGATION ||--o{ EDGES_INV_RECALL : "LED_TO"
    NODES_RECALL ||--o{ EDGES_INV_RECALL : "TRIGGERED_BY"
    NODES_RECALL ||--|{ QDRANT_RECALL_POINTS : "CHUNKS (1 or 2 per campaign)"
```

---

## 3. Joins Applied Between Tables

| # | Left Table | Right Table | Join Type | Join Condition / Key Normalization | Purpose |
|---|---|---|---|---|---|
| **J1** | `FLAT_RCL_POST_2010` *(filtered `RCLTYPECD = 'V'`, grouped by `CAMPNO`)* | `DOT_RECALLS_6AXG_EPIM` | `LEFT JOIN` | `TRIM(UPPER(r.CAMPNO)) = TRIM(UPPER(d."NHTSA ID"))` | Attaches `subject`, `completion_rate_pct`, and clickable `recall_link` URL to each deduplicated recall campaign. |
| **J2** | `FLAT_RCL_POST_2010` *(grouped by `CAMPNO`)* | `FLAT_RCL_QRTLY_RPTS` *(optional, deduped to `MAX(RPTNO)` per `CAMPNO`)* | `LEFT JOIN` | `TRIM(UPPER(r.CAMPNO)) = TRIM(UPPER(q.CAMPNO))` | Optional fallback/audit for remedy completion rate (`TTLREMEDIED / NULLIF(INVOLVED, 0)`) and historical quarterly trend. |
| **J3** | `NODES_RECALL` | `NODES_VEHICLE` *(via `EDGES_RECALL_VEHICLE`)* | `INNER JOIN` *(explode `affected_vehicle_keys[]`)* | `e.campaign_id = r.campaign_id` AND `e.vehicle_key = v.vehicle_key` (`"{MAKE}\|{MODEL}\|{YEAR}"`) | Builds `(Recall)-[:AFFECTS]->(Vehicle)` graph edges and aligns with EPA specs & runtime vPIC VIN decoding. |
| **J4** | `NODES_RECALL` | `NODES_COMPONENT` *(via `EDGES_RECALL_COMPONENT`)* | `INNER JOIN` *(explode `component_ids[]`)* | `e.campaign_id = r.campaign_id` AND `e.component_id = c.component_id` | Builds `(Recall)-[:TARGETS_COMPONENT]->(Component)` graph edges. |
| **J5** | `NODES_INVESTIGATION` | `NODES_RECALL` *(via `EDGES_INV_RECALL`)* | `INNER JOIN` | `normalize_campaign_id(inv.CAMPNO) = r.campaign_id` | **Critical Cross-Dataset Join:** `FLAT_INV` stores 6-char IDs (`24V031`) while `FLAT_RCL` stores 9-char IDs (`24V031000`). Normalizing both to `YY[VECT]-NNN` (`24V-031`) raises the PoC join rate from **28.6% → 100.0%**. |
| **J6** | `QDRANT_RECALL_POINTS` | `NODES_RECALL` | Logical FK (`parent_id`) | `q.parent_id = r.campaign_id` | Guarantees 1-to-1 referential integrity between Qdrant hybrid search hits and Neo4j `:Recall` nodes (verified in §7 Quality Gate). |

---

## 4. What Information Is Extracted (Field-to-Purpose Mapping)

1. **Identity & Cross-Reference Keys**
   - `CAMPNO` → canonical `campaign_id` (`24V-031`) and `campaign_id_9` (`24V031000`)
   - `MFGCAMPNO` → OEM recall number (indexed in BM25 sparse vector)
   - `FMVSS`, `RPNO`, `INFLUENCED_BY` → regulatory/initiation context
2. **Vehicle & Component Scope (Pre-Dedup Filtering)**
   - Filtered strictly to `RCLTYPECD == 'V'`, valid `YEARTXT` in `2018–2026` (dropping `9999`), and the 8 target OEMs (`TOYOTA`, `HONDA`, `FORD`, `CHEVROLET`, `TESLA`, `HYUNDAI`, `KIA`, `SUBARU`).
   - `MAKETXT`, `MODELTXT`, `YEARTXT` → aggregated into `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`.
   - `COMPNAME` → parsed into `l1_category` / `l2_subcategory` and aggregated into `component_ids[]`.
   - `MFR_COMP_PTNO` (plus `MFR_COMP_NAME`, `MFR_COMP_DESC`) → aggregated into `mfr_part_numbers[]` for exact-token BM25 retrieval.
3. **Urgent Safety Flags & Scale**
   - `DO_NOT_DRIVE` and `PARK_OUTSIDE` (`Yes`/`No` → `bool`) — indexed in both Qdrant and Neo4j for high-priority consumer safety warnings.
   - `POTAFF` → `units_affected` (`int64`).
   - `RCDATE`, `ODATE`, `BGMAN`, `ENDMAN`, `DATEA` → parsed into ISO dates (`YYYY-MM-DD`) and integer sort keys (`YYYYMMDD`).
4. **Grounded Natural-Language Content (Qdrant Chunks)**
   - `DESC_DEFECT` (defect summary, up to 6,000 chars)
   - `CONEQUENCE_DEFECT` (safety consequence, up to 2,000 chars)
   - `CORRECTIVE_ACTION` (official dealer remedy, up to 6,000 chars — never split mid-sentence; split into 2 linked chunks `defect_consequence` + `official_remedy` only if total > 600 tokens)
   - `NOTES` (supplementary NHTSA recall notes)
5. **Enrichment Fields (`dot_recalls_6axg_epim.csv`)**
   - `Subject` → concise headline for UI cards & graph node display
   - `Completion Rate % (Blank - Not Reported)` → `completion_rate_pct` (float, nullable when blank)
   - `Recall Link` → strip wrapper `Go to Recall (https://...)` to extract clean `source_url` / `recall_link` for clickable citations
   - *(Header quirk)* Strip whitespace from CSV column headers on load (`'Park Outside Advisory '` has a trailing space).
