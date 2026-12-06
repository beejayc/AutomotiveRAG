# Complaints Dataset Skeleton & Schema Specification

> **Source Folder:** `dataset/rawdata/complaints/`  
> **Pipeline Stage:** Bronze → Silver → Gold (Qdrant Hybrid Search & Neo4j Knowledge Graph)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)

---

## 1. Files in `dataset/rawdata/complaints/`

| File | Role | Format | Ingested? | Key Notes |
|---|---|---|---|---|
| `COMPLAINTS_RECEIVED_2025-2026.zip` | **Primary Recent Complaints** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **51 cols** (`220,986` raw rows; inner `COMPLAINTS_RECEIVED_2025-2026.txt`) | **Yes (Core — Graph + Qdrant)** | Covers 2025–2026 received complaints (`LDATE`). Contains 1,341+ ragged double quotes in `CDESCR` (must parse with `QUOTE_NONE`). Mixes `PROD_TYPE` (`V`: 217,811, `T`: 1,497, `E`: 840, `C`: 838) — filter `PROD_TYPE == 'V'` before deduplication. |
| `COMPLAINTS_RECEIVED_2020-2024.zip` | **Historical Complaints** (NHTSA ODI) | Headerless TSV (`\t`), `QUOTE_NONE`, **51 cols** (`418,885` raw rows; inner `COMPLAINTS_RECEIVED_2020-2024.txt`) | **Yes (Full for Graph; Windowed for Qdrant)** | Unioned with `2025-2026` (`639,871` total raw rows). Used 100% for Neo4j `HAS_DEFECT_STATS` rollups; Qdrant indexes all crash/fire/injury/death complaints from 2020–2024 plus all complaints with `LDATE >= 20240101`. |
| `CMPL.txt` | **Official NHTSA Schema Spec** | Plain text (updated Apr 30, 2026) | **No (Reference)** | Documents all 51 field positions, code tables (`CMPL_TYPE`, `PROD_TYPE`, etc.), May 2021 content changes, and Apr 2026 additions (`STATE_OF_INCIDENT`, `VEHICLE_OPERATOR`). Archived in Bronze for provenance. |
| `manifest.json` | **Download Provenance** | JSON | **Metadata Only** | Stores `source_url`, `filename`, `downloaded_at`, `sha256`, `byte_size`, and `verified` status for all Bronze files. |

---

## 2. Database Schema Diagram (Tables, Primary Keys & Relationships)

### 2.1 Bronze / Staging Source Table (`COMPLAINTS_RECEIVED` — 51 Columns)

Both `COMPLAINTS_RECEIVED_2020-2024.zip` and `COMPLAINTS_RECEIVED_2025-2026.zip` share the exact 51-column NHTSA schema and are unioned into a single Bronze staging table before filtering `PROD_TYPE = 'V'` and deduplicating by `ODINO`.

```mermaid
erDiagram
    COMPLAINTS_RECEIVED {
        varchar CMPLID PK "Col 1: Mutable NHTSA sequence ID (unique per raw row)"
        varchar ODINO "Col 2: True complaint group key (34.12% span 2-7 rows)"
        varchar MFR_NAME "Col 3: Manufacturer Name"
        varchar MAKETXT "Col 4: Vehicle/Equipment Make"
        varchar MODELTXT "Col 5: Vehicle/Equipment Model"
        varchar YEARTXT "Col 6: Model Year (drop 9999)"
        char CRASH "Col 7: Crash flag (Y/N)"
        varchar FAILDATE "Col 8: Incident date (YYYYMMDD)"
        char FIRE "Col 9: Fire flag (Y/N)"
        int INJURED "Col 10: Persons injured count"
        int DEATHS "Col 11: Fatalities count"
        varchar COMPDESC "Col 12: Component hierarchy (L1 or L1:L2)"
        varchar CITY "Col 13: Consumer city (DROPPED - PII)"
        varchar STATE "Col 14: Consumer state code"
        varchar VIN "Col 15: 11-char truncated VIN prefix"
        varchar DATEA "Col 16: Date added to file (YYYYMMDD)"
        varchar LDATE "Col 17: Date received by NHTSA (YYYYMMDD)"
        int MILES "Col 18: Mileage at failure (85.3% null)"
        int OCCURENCES "Col 19: Number of occurrences"
        text CDESCR "Col 20: Narrative (up to 2048 chars; ragged quotes; PII)"
        varchar CMPL_TYPE "Col 21: Source code (IVOQ, VOQ, MAVQ, EWR, etc.)"
        char POLICE_RPT_YN "Col 22: Police report flag (Y/N)"
        varchar PURCH_DT "Col 23: Purchase date (YYYYMMDD)"
        char ORIG_OWNER_YN "Col 24: Original owner flag (Y/N)"
        int VEH_SPEED "Col 32: Vehicle speed at incident"
        varchar DEALER_TEL "Col 42: Dealer phone (DROPPED - PII)"
        varchar PROD_TYPE "Col 46: Filter V=Vehicle only (drop T/E/C)"
        char MEDICAL_ATTN "Col 48: Medical attention required (Y/N)"
        char VEHICLES_TOWED_YN "Col 49: Vehicle towed flag (Y/N)"
        varchar STATE_OF_INCIDENT "Col 50: Incident state code (Apr 2026)"
        varchar VEHICLE_OPERATOR "Col 51: AV fleet operator e.g. Waymo/Tesla (Apr 2026)"
    }
```

> **Note on remaining Bronze columns:** Columns 25–31 (`ANTI_BRAKES_YN`, `CRUISE_CONT_YN`, `NUM_CYLS`, `DRIVE_TRAIN`, `FUEL_SYS`, `FUEL_TYPE`, `TRANS_TYPE`) are sparse legacy vehicle attributes; columns 33–38 & 47 (`DOT`, `TIRE_SIZE`, `LOC_OF_TIRE`, `TIRE_FAIL_TYPE`, `ORIG_EQUIP_YN`, `MANUF_DT`, `REPAIRED_YN`) are tire/equipment-only; columns 39–40 (`SEAT_TYPE`, `RESTRAINT_TYPE`) are child-seat-only; and columns 41–45 (`DEALER_NAME`, `DEALER_TEL`, `DEALER_CITY`, `DEALER_STATE`, `DEALER_ZIP`) are dealer contact fields excluded from Gold/Qdrant.

### 2.2 Silver / Gold Canonical Tables (Graph Rollups + Vector Store)

```mermaid
erDiagram
    SILVER_COMPLAINTS {
        varchar odino PK "Canonical complaint ID (deduped from PROD_TYPE='V')"
        varchar_array cmpl_ids "Aggregated raw CMPLIDs for provenance"
        varchar vehicle_key FK "-> NODES_VEHICLE.vehicle_key (MAKE|MODEL|YEAR)"
        varchar make "Canonical OEM (8 target makes)"
        varchar model "Canonical Model"
        int year "Model Year (2018-2026)"
        varchar_array component_ids "Aggregated canonical component_id[]"
        varchar_array component_l1s "Aggregated L1 categories[]"
        varchar vin_prefix "11-char NHTSA VIN prefix"
        int event_date "YYYYMMDD: FAILDATE with LDATE fallback"
        int ldate "YYYYMMDD received date (Qdrant window filter)"
        boolean crash_flag "MAX(CRASH == 'Y')"
        boolean fire_flag "MAX(FIRE == 'Y')"
        int injured_count "MAX(INJURED)"
        int deaths_count "MAX(DEATHS)"
        boolean medical_attn "MAX(MEDICAL_ATTN == 'Y')"
        boolean vehicles_towed "MAX(VEHICLES_TOWED_YN == 'Y')"
        int miles "Nullable: 1..500000 valid; 0 separate; >500k or blank -> null"
        boolean mileage_valid "True iff 1 <= miles <= 500000"
        boolean mileage_is_zero "True iff raw MILES == 0"
        varchar state_of_incident "2-char incident state (fallback consumer STATE)"
        varchar vehicle_operator "AV fleet operator (non-PII, nullable)"
        varchar_array extracted_dtc_codes "Regex-extracted SAE J2012 codes from CDESCR"
        varchar_array extracted_campaign_ids "Regex-extracted normalized Recall IDs from CDESCR"
        text cdescr_redacted "Smart-cased & 2-stage PII-redacted narrative"
        boolean in_qdrant_window "True if crash/fire/injury/death OR ldate >= 20240101"
    }

    NODES_VEHICLE {
        varchar vehicle_key PK "MAKE|MODEL|YEAR (e.g. FORD|F-150|2022)"
        varchar make "Canonical OEM"
        varchar model "Canonical Model"
        int year "Model Year (2018-2026)"
    }

    NODES_COMPONENT {
        varchar component_id PK "L1 or L1__L2 (excludes UNKNOWN OR OTHER in rollups)"
        varchar name_canonical "Normalized Component Name"
        varchar l1_category "Top-level System"
        varchar l2_subcategory "Nullable Sub-system (85.8% null in complaints)"
    }

    NODES_RECALL {
        varchar campaign_id PK "Canonical Recall ID (e.g. 24V-031)"
    }

    NODES_DTC {
        varchar code PK "SAE J2012 DTC Code (e.g. P0301)"
    }

    EDGES_VEHICLE_DEFECT_STATS {
        varchar vehicle_key PK,FK "-> NODES_VEHICLE.vehicle_key"
        varchar component_id PK,FK "-> NODES_COMPONENT.component_id"
        int complaint_count "COUNT(DISTINCT odino) across 2020-2026"
        int crash_count "SUM(crash_flag)"
        int fire_count "SUM(fire_flag)"
        int injury_count "SUM(injured_count)"
        int death_count "SUM(deaths_count)"
        int towed_count "SUM(vehicles_towed)"
        int medical_attn_count "SUM(medical_attn)"
        float avg_mileage_valid "AVG(miles) WHERE mileage_valid = true"
        int mileage_count "COUNT(*) WHERE mileage_valid = true"
        int latest_complaint_date "MAX(event_date) YYYYMMDD"
    }

    QDRANT_COMPLAINT_POINTS {
        uuid point_id PK "uuid5(DNS, complaint:{odino}:0)"
        varchar source_id FK "-> SILVER_COMPLAINTS.odino (parent_id)"
        varchar doc_type "Constant: complaint"
        varchar source_authority "Constant: owner_report"
        varchar_array makes "Indexed keyword[]"
        varchar_array models "Indexed keyword[]"
        int_array years "Indexed integer[]"
        varchar_array vehicle_keys "Indexed keyword[] -> NODES_VEHICLE"
        varchar_array component_l1s "Indexed keyword[]"
        varchar_array component_ids "Indexed keyword[] -> NODES_COMPONENT"
        varchar_array campaign_ids "Indexed keyword[] -> NODES_RECALL (cited in CDESCR)"
        varchar_array dtc_codes "Indexed keyword[] -> NODES_DTC (cited in CDESCR)"
        boolean crash_flag "Indexed bool"
        boolean fire_flag "Indexed bool"
        int event_date "Indexed integer (YYYYMMDD)"
        text text_dense "Contextual header + redacted CDESCR (1 atomic chunk)"
        text text_sparse "Header + redacted CDESCR + extracted DTC/Recall tokens"
    }

    SILVER_COMPLAINTS }o--|| NODES_VEHICLE : "REPORTS_ON (vehicle_key)"
    SILVER_COMPLAINTS }o--o{ NODES_COMPONENT : "MENTIONS_COMPONENT (component_ids[])"
    SILVER_COMPLAINTS }o--o{ NODES_DTC : "CITES_DTC (extracted_dtc_codes[])"
    SILVER_COMPLAINTS }o--o{ NODES_RECALL : "CITES_RECALL (extracted_campaign_ids[])"
    NODES_VEHICLE ||--o{ EDGES_VEHICLE_DEFECT_STATS : "HAS_DEFECT_STATS"
    NODES_COMPONENT ||--o{ EDGES_VEHICLE_DEFECT_STATS : "DEFECT_STATS_FOR"
    SILVER_COMPLAINTS ||--o| QDRANT_COMPLAINT_POINTS : "INDEXED_IF_IN_WINDOW (0 or 1 chunk)"
```

---

## 3. Joins Applied Between Tables

| # | Left Table | Right Table | Join Type | Join Condition / Key Normalization | Purpose |
|---|---|---|---|---|---|
| **J1** | `COMPLAINTS_RECEIVED` *(filtered `PROD_TYPE = 'V'`)* | `SILVER_COMPLAINTS` | Fan-in Aggregation (`GROUP BY ODINO`) | `GROUP BY TRIM(ODINO)` after filtering `PROD_TYPE = 'V'` | Resolves multi-component fan-out (`34.12%` of ODINOs span 2–7 rows) into one canonical complaint per `ODINO`, preserving `cmpl_ids[]` for provenance and aggregating `component_ids[]` and `component_l1s[]`. Filtering `PROD_TYPE = 'V'` first prevents Tires/Equipment/Child Seats from colliding on shared `ODINO`s. |
| **J2** | `SILVER_COMPLAINTS` | `NODES_VEHICLE` | `INNER JOIN` *(scope filter)* | `c.vehicle_key = v.vehicle_key` (`"{MAKE}\|{MODEL}\|{YEAR}"` for MY `2018–2026` and 8 target OEMs) | Links every in-scope complaint to a canonical `:Vehicle` node shared with Recalls, TSBs, Investigations, EPA specs, and runtime vPIC VIN decoding. |
| **J3** | `NODES_VEHICLE` | `NODES_COMPONENT` *(via `EDGES_VEHICLE_DEFECT_STATS`)* | Rollup Aggregation (`GROUP BY vehicle_key, component_id`) | Explode `SILVER_COMPLAINTS.component_ids[]` where `component_id != 'UNKNOWN_OR_OTHER'` → join `vehicle_key` to `NODES_VEHICLE` and `component_id` to `NODES_COMPONENT` | Builds `(Vehicle)-[:HAS_DEFECT_STATS]->(Component)` graph edges across the full `2020–2026` received corpus without bloating Neo4j Aura Free with raw complaint nodes. *Note: multi-component ODINOs increment each linked component; do not sum counts across edges for vehicle totals.* |
| **J4** | `SILVER_COMPLAINTS` | `NODES_DTC` | Regex Cross-Reference (`LEFT SEMI / ARRAY MATCH`) | `UPPER(dtc) IN (SELECT code FROM NODES_DTC)` for SAE J2012 patterns extracted from `CDESCR` (`7.3k+` hits) | Populates `dtc_codes[]` payload index and BM25 `text_sparse` tokens on `QDRANT_COMPLAINT_POINTS` so queries by OBD-II trouble code retrieve matching owner reports. |
| **J5** | `SILVER_COMPLAINTS` | `NODES_RECALL` | Regex Cross-Reference (`LEFT SEMI / ARRAY MATCH`) | `normalize_campaign_id(match) = r.campaign_id` (`YY[VECT]-NNN`) for NHTSA recall IDs extracted from `CDESCR` (`21.3k+` hits) | Populates `campaign_ids[]` payload index and BM25 `text_sparse` tokens on `QDRANT_COMPLAINT_POINTS`, linking owner reports that cite an active or prior recall campaign. |
| **J6** | `QDRANT_COMPLAINT_POINTS` | `SILVER_COMPLAINTS`, `NODES_VEHICLE`, `NODES_COMPONENT`, `NODES_RECALL`, `NODES_DTC` | Logical FKs *(pre-indexing Quality Gate)* | `q.source_id = c.odino`; `q.vehicle_keys[] ⊆ NODES_VEHICLE.vehicle_key`; `q.component_ids[] ⊆ NODES_COMPONENT.component_id`; `q.campaign_ids[] ⊆ NODES_RECALL.campaign_id`; `q.dtc_codes[] ⊆ NODES_DTC.code` | Guarantees 100% cross-store referential integrity between Qdrant hybrid search hits (`~75k–110k` windowed points) and the Neo4j Knowledge Graph (verified in §7 Quality Gate). |

---

## 4. What Information Is Extracted (Field-to-Purpose Mapping)

1. **Identity & Provenance Keys**
   - `ODINO` → primary complaint key (`odino`, Qdrant `source_id` / `parent_id`, deterministic `point_id = uuid5(DNS, "complaint:{odino}:0")`).
   - `CMPLID` → mutable NHTSA row sequence number; aggregated into `cmpl_ids[]` for Bronze lineage only (never used as a stable PK downstream).
   - `VIN` → already 11-char truncated by NHTSA; retained in Silver (`vin_prefix`) for optional offline vPIC batch enrichment (`DecodeVINValuesBatch`).
   - `CMPL_TYPE` → complaint intake channel (`IVOQ`, `VOQ`, `MAVQ`, `EWR`, `DP`, `RC`, etc.).
2. **Vehicle & Component Scope (Pre-Dedup Filtering)**
   - `PROD_TYPE` → filtered strictly to `'V'` (Vehicle) **before** `ODINO` grouping, dropping Tires (`T`), Equipment (`E`), and Child Restraints (`C`).
   - `MAKETXT`, `MODELTXT`, `YEARTXT` → normalized via the shared §3.3 canonicalizer into `vehicle_key` (`"{MAKE}|{MODEL}|{YEAR}"`), scoped to MY `2018–2026` (dropping `9999`) and the 8 target OEMs (`TOYOTA`, `HONDA`, `FORD`, `CHEVROLET`, `TESLA`, `HYUNDAI`, `KIA`, `SUBARU`).
   - `COMPDESC` → parsed into `l1_category` (always populated) and `l2_subcategory` (nullable — `85.8%` of complaints are L1-only) to form `component_id` (`L1` or `L1__L2`). Records mapped to `UNKNOWN OR OTHER` (`9.9%` of complaints) are flagged and excluded from `HAS_DEFECT_STATS` graph edges to avoid noisy hub nodes.
3. **Temporal & Mileage Rules**
   - `event_date` (`YYYYMMDD` integer + ISO date) → derived from `FAILDATE` with deterministic fallback to `LDATE` when `FAILDATE` is blank or invalid.
   - `LDATE` → NHTSA received date; drives the **Qdrant Volume-Control Window** (`LDATE >= 20240101` OR severity flag true across `2020–2026`), keeping Qdrant at `~75k–110k` high-signal points within the 1 GB Free Tier while Neo4j `HAS_DEFECT_STATS` aggregates 100% of `2020–2026`.
   - `MILES` → `85.3%` empty in raw files; parsed under strict validity rules:
     - Empty or `> 500,000` → `miles = null`, `mileage_valid = false` (omitted from Qdrant contextual header and `avg_mileage_valid`).
     - `0` → `mileage_is_zero = true`, `mileage_valid = false` (handled separately from valid positive mileage because May 2021 NHTSA system changes coerced previously blank numerics to `0`).
     - `1..500,000` → `mileage_valid = true` (included in `avg_mileage_valid`, `mileage_count`, and Qdrant header `{mileage} mi`).
4. **Severity, Incident & Autonomous Fleet Signals**
   - `CRASH`, `FIRE` (`'Y'`/`'N'` → `bool`), `INJURED`, `DEATHS` (`int`) → drive both `HAS_DEFECT_STATS` rollups and the Qdrant severity inclusion rule (all crash/fire/injury/death complaints from `2020–2026` are indexed regardless of `LDATE`).
   - `MEDICAL_ATTN` (`'Y'`/`'N'` → `bool`) and `VEHICLES_TOWED_YN` (`'Y'`/`'N'` → `bool`) → retained in Silver and aggregated into `medical_attn_count` and `towed_count` on `EDGES_VEHICLE_DEFECT_STATS`.
   - `STATE_OF_INCIDENT` (Col 50, added Apr 30, 2026) → retained as incident geography (with `STATE` as consumer-state context).
   - `VEHICLE_OPERATOR` (Col 51, added Apr 30, 2026) → retained as an autonomous vehicle fleet operator flag (e.g., `Waymo LLC`, `Tesla, Inc.`, `Zoox, Inc.`, `Avride Inc.`) — explicitly treated as non-consumer-PII commercial fleet metadata.
5. **Grounded Narrative, Conditional Smart Casing & 2-Stage PII Redaction (`CDESCR`)**
   - Parsed with `delimiter="\t"` and `quoting=QUOTE_NONE` (UTF-8 with `cp1252` fallback) to handle `1,341+` ragged double quotes without row corruption.
   - **Conditional Smart Casing:** Applied only when `uppercase_alpha_ratio > 0.80` (preserves the `99%` of 2025–2026 complaints that are already mixed-case while normalizing legacy ALL-CAPS entries and whitelisting automotive acronyms like `ABS`, `ADAS`, `AEB`, `OBD`, `VIN`, `EV`).
   - **Stage 1 (Deterministic Regex on `CDESCR`):** Redacts emails (`[REDACTED_EMAIL]`), phone numbers (`[REDACTED_PHONE]`), embedded 17-char full VINs (`[REDACTED_VIN]`), and street addresses/ZIP+4/SSN-like IDs (`[REDACTED_ADDRESS]` / `[REDACTED_ID]`).
   - **Stage 2 (NER via Microsoft Presidio / spaCy on `CDESCR`):** Redacts `PERSON` names (`[REDACTED_NAME]`) while preserving states, highways, OEMs, and vehicle models. Drops consumer `CITY` (Col 13) and `DEALER_TEL` (Col 42) from Gold/Qdrant. Emits `pii_redaction_report.json` and enforces a **0-leakage Quality Gate** before indexing.
   - **Cross-Reference Extraction & Atomic Chunking:** Extracts OBD-II DTC codes (`7.3k+` hits) and NHTSA Recall IDs (`21.3k+` hits) from `CDESCR` into `dtc_codes[]` / `campaign_ids[]` and `text_sparse`. Emits **1 atomic Qdrant chunk per `ODINO`** (`~100% ≤ 500` tokens, max `2,048` chars) with contextual header:
     `[COMPLAINT #{odino} | {year} {make} {model} | {component_l1s} | Crash:{Y/N} Fire:{Y/N}{ | {mileage} mi if valid}]`.
