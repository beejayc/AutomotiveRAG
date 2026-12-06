# Investigations Dataset Skeleton & Schema Specification

> **Source Folder:** `dataset/rawdata/investigations/`  
> **Pipeline Stage:** Bronze → Silver → Gold (Qdrant Hybrid Search & Neo4j Knowledge Graph)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)

---

## 1. Files in `dataset/rawdata/investigations/`

| File | Role | Format | Ingested? | Key Notes |
|---|---|---|---|---|
| `FLAT_INV.zip` *(contains `FLAT_INV.txt`)* | **Primary Defect Investigations Dataset** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **11 cols** (154,518 rows; 5,363 unique actions; 4.31 MB zip / 390.7 MB txt) | **Yes (Core)** | Composite row grain per `(NHTSA ACTION NUMBER × Vehicle × Component × optional CAMPNO)` (~28.8x average fan-out). Drop `YEAR == '9999'` / blank (8,333 rows) and filter to MY `2018–2026` + 8 target OEMs (~114–150 PoC actions). |
| `INV.txt` | **Official NHTSA Schema Spec** | Plain text (2,057 bytes) | **No (Reference)** | Documents all 11 field positions, sizes (`SUBJECT` 200 chars, `SUMMARY` 6,000 chars), and change log (last updated Sep 5, 2023). Archived in Bronze for provenance. |
| `manifest.json` | **Download Provenance** | JSON (650 bytes) | **Metadata Only** | Stores `source_url`, `downloaded_at`, `sha256`, `byte_size`, and `verified` status for `FLAT_INV.zip` and `INV.txt`. |

---

## 2. Database Schema Diagram (Tables, Primary Keys & Relationships)

### 2.1 Bronze / Staging Source Table

`FLAT_INV` has no single-column surrogate key in the raw file; each row represents one combination of investigation action, vehicle, component, and (optionally) linked recall campaign (`73,023` rows carry 6-char `CAMPNO`, `52,742` rows carry 9-char `CAMPNO`, remainder blank).

```mermaid
erDiagram
    FLAT_INV {
        varchar NHTSA_ACTION_NUMBER PK "Col 1: CHAR(10) - Investigation ID (e.g. PE24001)"
        varchar MAKE PK "Col 2: CHAR(25) - Vehicle/Equipment Make"
        varchar MODEL PK "Col 3: CHAR(256) - Vehicle/Equipment Model"
        varchar YEAR PK "Col 4: CHAR(4) - Model Year (drop 9999 / blank)"
        varchar COMPNAME PK "Col 5: CHAR(256) - Component Hierarchy (L1:L2:...)"
        varchar MFR_NAME "Col 6: CHAR(40) - Manufacturer Name"
        varchar ODATE "Col 7: CHAR(8) - Date Opened (YYYYMMDD)"
        varchar CDATE "Col 8: CHAR(8) - Date Closed (YYYYMMDD; blank = OPEN)"
        varchar CAMPNO PK,FK "Col 9: CHAR(9) - Recall Campaign ID (6-char 24V031 or 9-char 05E069000; nullable)"
        varchar SUBJECT "Col 10: CHAR(200) - Investigation Subject Headline"
        text SUMMARY "Col 11: CHAR(6000) - Detailed Narrative (35.86% ALL-CAPS; max 5,902 chars)"
    }
```

### 2.2 Silver / Gold Canonical Tables (Graph + Vector Store)

```mermaid
erDiagram
    NODES_INVESTIGATION {
        varchar action_number PK "Canonical NHTSA Action Number (e.g. PE24001)"
        varchar inv_type "Derived alpha prefix (PE, EA, RQ, DP, AQ, SQ, EQ, ID, C, TA, RP)"
        varchar status "Derived: OPEN if CDATE is null/blank else CLOSED"
        date open_date "Parsed from ODATE (YYYY-MM-DD)"
        date close_date "Parsed from CDATE (nullable)"
        varchar subject "Smart-cased SUBJECT headline"
        text summary "Conditionally smart-cased SUMMARY narrative"
        varchar_array linked_campaign_ids "Normalized campaign_id[] (e.g. 24V-031)"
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

    NODES_RECALL {
        varchar campaign_id PK "Canonical ID (e.g. 24V-031)"
        varchar campaign_id_9 UK "9-char NHTSA ID (e.g. 24V031000)"
        varchar subject "Recall Headline"
        boolean do_not_drive "May 2025 Urgent Advisory"
        boolean park_outside "May 2025 Urgent Advisory"
    }

    EDGES_INV_VEHICLE {
        varchar action_number PK,FK "-> NODES_INVESTIGATION.action_number"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE.vehicle_key"
    }

    EDGES_INV_COMPONENT {
        varchar action_number PK,FK "-> NODES_INVESTIGATION.action_number"
        varchar component_id PK,FK "-> NODES_COMPONENT.component_id"
    }

    EDGES_INV_RECALL {
        varchar action_number PK,FK "-> NODES_INVESTIGATION.action_number"
        varchar campaign_id PK,FK "-> NODES_RECALL.campaign_id"
    }

    QDRANT_INV_POINTS {
        uuid point_id PK "uuid5(DNS, investigation:{action_number}:{chunk_idx})"
        varchar parent_id FK "-> NODES_INVESTIGATION.action_number"
        varchar source_id FK "-> NODES_INVESTIGATION.action_number"
        varchar doc_type "Constant: investigation"
        varchar source_authority "Constant: official_safety"
        varchar_array makes "Indexed keyword[]"
        varchar_array models "Indexed keyword[]"
        int_array years "Indexed integer[]"
        varchar_array vehicle_keys "Indexed keyword[]"
        varchar_array component_l1s "Indexed keyword[]"
        varchar_array component_ids "Indexed keyword[]"
        varchar_array campaign_ids "Indexed keyword[] (normalized linked recalls)"
        int event_date "YYYYMMDD sort key (from ODATE)"
        text text_dense "Contextual header + smart-cased SUMMARY chunk"
        text text_sparse "Header + PE24001/PE24-001 + linked campaign_ids for BM25"
    }

    NODES_INVESTIGATION ||--o{ EDGES_INV_VEHICLE : "INVESTIGATES"
    NODES_VEHICLE ||--o{ EDGES_INV_VEHICLE : "INVESTIGATED_BY"
    NODES_INVESTIGATION ||--o{ EDGES_INV_COMPONENT : "FOCUSES_ON"
    NODES_COMPONENT ||--o{ EDGES_INV_COMPONENT : "FOCUSED_ON_BY"
    NODES_INVESTIGATION ||--o{ EDGES_INV_RECALL : "LED_TO"
    NODES_RECALL ||--o{ EDGES_INV_RECALL : "TRIGGERED_BY"
    NODES_INVESTIGATION ||--|{ QDRANT_INV_POINTS : "CHUNKS (1 atomic or 600-tok split w/ 80-tok overlap)"
```

---

## 3. Joins Applied Between Tables

| # | Left Table | Right Table | Join Type | Join Condition / Key Normalization | Purpose |
|---|---|---|---|---|---|
| **J1** | `FLAT_INV` *(Bronze, filtered `YEAR IN 2018..2026`, drop `9999`/blank, target 8 OEMs)* | `NODES_INVESTIGATION` *(Silver/Gold)* | Fan-in `GROUP BY` | `TRIM(UPPER("NHTSA ACTION NUMBER"))` → `action_number` | Collapses composite `(action × vehicle × component × campno)` fan-out (~28.8x raw) into one canonical `:Investigation` node while aggregating `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`, `component_ids[]`, and normalized `linked_campaign_ids[]`. |
| **J2** | `NODES_INVESTIGATION` | `NODES_VEHICLE` *(via `EDGES_INV_VEHICLE`)* | `INNER JOIN` *(explode `affected_vehicle_keys[]`)* | `e.action_number = inv.action_number` AND `e.vehicle_key = v.vehicle_key` (`"{MAKE}\|{MODEL}\|{YEAR}"`) | Builds `(Investigation)-[:INVESTIGATES]->(Vehicle)` graph edges aligned with EPA specs and runtime vPIC VIN decoding. |
| **J3** | `NODES_INVESTIGATION` | `NODES_COMPONENT` *(via `EDGES_INV_COMPONENT`)* | `INNER JOIN` *(explode `component_ids[]`)* | `e.action_number = inv.action_number` AND `e.component_id = c.component_id` | Builds `(Investigation)-[:FOCUSES_ON]->(Component)` graph edges. |
| **J4** | `NODES_INVESTIGATION` | `NODES_RECALL` *(via `EDGES_INV_RECALL`)* | `INNER JOIN` *(explode `linked_campaign_ids[]`)* | `normalize_campaign_id(inv.CAMPNO) = r.campaign_id` *(6-char `24V031` → `24V-031` / `24V031000`; 9-char `24V031000` → `24V-031`)* | **Critical Cross-Dataset Join:** Post-2015 `FLAT_INV` stores 6-char `CAMPNO` (`24V031`, 73,023 rows) whereas `FLAT_RCL` stores 9-char (`24V031000`). Raw string join fails on **71.4%** of PoC links; normalizing both to `YY[VECT]-NNN` (and 9-char padded `campaign_id_9`) lifts the `INV → RCL` join rate from **28.6% → 100.0%** (verified ≥ 98% in §7 Quality Gate). |
| **J5** | `QDRANT_INV_POINTS` | `NODES_INVESTIGATION` | Logical FK (`parent_id` / `source_id`) | `q.parent_id = inv.action_number` | Guarantees 1-to-1 referential integrity between Qdrant hybrid search hits and Neo4j `:Investigation` nodes, and enables parent chunk reconstruction. |
| **J6** | `QDRANT_INV_POINTS` | `NODES_RECALL` / `NODES_VEHICLE` / `NODES_COMPONENT` | Logical Array FKs | `q.campaign_ids[] ⊆ NODES_RECALL.campaign_id`, `q.vehicle_keys[] ⊆ NODES_VEHICLE.vehicle_key`, `q.component_ids[] ⊆ NODES_COMPONENT.component_id` | Enables unified cross-store filtering and citation resolution across vector search and Knowledge Graph (verified in §7 Quality Gate). |

---

## 4. What Information Is Extracted (Field-to-Purpose Mapping)

1. **Identity, Derived Type & Lifecycle Status**
   - `NHTSA ACTION NUMBER` → canonical `action_number` (e.g., `PE24001`).
   - **Derived `inv_type`:** No `INVTYPE` column exists in `FLAT_INV`; parsed deterministically from the leading alpha prefix of `NHTSA ACTION NUMBER` across all 11 observed NHTSA action types:
     - `PE` (Preliminary Evaluation), `EA` (Engineering Analysis), `RQ` (Recall Query), `DP` (Defect Petition), `AQ` (Audit Query), `SQ` (Safety Query), `EQ` (Equipment Query), `ID` (Investigation/Defect), `C` (Compliance), `TA` (Technical Analysis), `RP` (Rulemaking Petition).
   - **Derived `status`:** No `STATUS` column exists in `FLAT_INV`; derived from `CDATE` nullability (`"OPEN"` if `CDATE` is null/empty, else `"CLOSED"`).
   - `ODATE`, `CDATE` → parsed from `YYYYMMDD` into ISO dates (`open_date`, `close_date`) and integer sort key `event_date` (`YYYYMMDD` from `ODATE`).
2. **Recall Cross-Reference (`CAMPNO` Normalization)**
   - `CAMPNO` (nullable; an investigation may link to 0, 1, or multiple campaigns across rows) → normalized from both 6-char (`24V031`) and 9-char (`24V031000`) formats into canonical `campaign_id` (`24V-031`) and `campaign_id_9` (`24V031000`), aggregated into `linked_campaign_ids[]` and materialized as `EDGES_INV_RECALL` (`LED_TO`).
3. **Vehicle & Component Scope (Pre-Dedup Filtering)**
   - Drop rows with `YEAR == '9999'` or blank (8,333 raw rows), and filter to PoC scope (`YEAR` in `2018–2026` and 8 target OEMs: `TOYOTA`, `HONDA`, `FORD`, `CHEVROLET`, `TESLA`, `HYUNDAI`, `KIA`, `SUBARU`).
   - `MAKE`, `MODEL`, `YEAR` (with `MFR_NAME` for alias disambiguation) → canonicalized via §3.3 entity resolution into `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`.
   - `COMPNAME` → parsed into `l1_category` / `l2_subcategory` (`component_id = L1` if L2 is null, else `L1__L2`) and aggregated into `component_ids[]` and `component_l1s[]`.
4. **Grounded Natural-Language Content & Conditional Smart Casing (Qdrant Chunks)**
   - `SUBJECT` (up to 200 chars) + `SUMMARY` (p95 = 3,032 chars, max = 5,902 chars).
   - **Conditional Acronym-Preserving Smart Casing:** Applied **only when `uppercase_alpha_ratio > 0.80`**, cleanly normalizing the **35.86% ALL-CAPS** investigation summaries without mangling already mixed-case narratives, while whitelisting automotive acronyms (`ABS`, `ESC`, `AWD`, `FWD`, `HVAC`, `OBD`, `VIN`, `SRS`, `LED`, `EV`, `ADAS`, `AEB`) and IDs (`P0301`, `24V-031`).
   - **Chunking Rule (`doc_type = "investigation"`, `source_authority = "official_safety"`):**
     - **1 atomic chunk** if ≤ 600 tokens.
     - If > 600 tokens, sentence-boundary split with **80-token overlap** and repeated contextual header:  
       `[INVESTIGATION {action_num} ({inv_type}) | Status: {status} | Linked Recall: {campaign_ids}]`
     - Deterministic Point ID: `uuid5(NAMESPACE_DNS, f"investigation:{action_number}:{chunk_index}")`.
5. **Dual-Vector BM25 Exact-Token Enrichment (`text_sparse`)**
   - Appends both non-hyphenated and hyphenated forms of `NHTSA ACTION NUMBER` (e.g., `PE24001 PE24-001`) plus normalized and 9-char `linked_campaign_ids` (`24V-031 24V031000`) to `text_sparse` so exact-ID lexical queries match regardless of user formatting.
