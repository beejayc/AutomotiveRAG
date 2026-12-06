# AutomotiveRAG — Unified Database Schema & Cross-Datasource Joins

> **Scope:** End-to-End Medallion Schema (Bronze Staging → Silver Canonical → Gold Knowledge Graph & Qdrant Hybrid Search + Runtime vPIC)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)  
> **Per-Datasource Skeletons:**
> - [recall-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/recall-dataset-skeletion.md)
> - [complaints-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/complaints-dataset-skeletion.md)
> - [tsbs-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tsbs-dataset-skeletion.md)
> - [investigations-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/investigations-dataset-skeletion.md)
> - [dtc-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dtc-dataset-skeletion.md)
> - [epa-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/epa-dataset-skeletion.md)

---

## 1. Datasource & File Inventory

| Datasource Folder | Ingested Data File(s) | Format & Width | Verified Raw Rows | Spec / Metadata Files (Not Ingested) | Skeleton Doc |
|---|---|---|---|---|---|
| `dataset/rawdata/recalls/` | `FLAT_RCL_POST_2010.zip` *(primary)*<br>`dot_recalls_6axg_epim.csv` *(enrichment)*<br>`FLAT_RCL_Qrtly_Rpts.zip` *(optional)* | TSV `QUOTE_NONE` (29 cols)<br>CSV (15 cols)<br>TSV `QUOTE_NONE` (13 cols) | 248,956<br>30,515<br>77,444 | `RCL.txt`, `RCL_Qtrly_Rpts.txt`, `manifest.json` | [recall-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/recall-dataset-skeletion.md) |
| `dataset/rawdata/complaints/` | `COMPLAINTS_RECEIVED_2025-2026.zip`<br>`COMPLAINTS_RECEIVED_2020-2024.zip` | TSV `QUOTE_NONE` (51 cols) | 220,986<br>418,885 | `CMPL.txt`, `manifest.json` | [complaints-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/complaints-dataset-skeletion.md) |
| `dataset/rawdata/tsbs/` | `TSBS_RECEIVED_2015-2019.zip`<br>`TSBS_RECEIVED_2020-2024.zip`<br>`TSBS_RECEIVED_2025-2026.zip` | TSV `QUOTE_NONE` (14 cols)<br>*(excludes lossy `MFR_COMMS_*.zip` CSV)* | 3 chunks (34.65× fan-out) | `TSBS.txt`, `manifest.json` | [tsbs-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tsbs-dataset-skeletion.md) |
| `dataset/rawdata/investigations/` | `FLAT_INV.zip` | TSV `QUOTE_NONE` (11 cols) | 154,518 (5,363 actions) | `INV.txt`, `manifest.json` | [investigations-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/investigations-dataset-skeletion.md) |
| `dataset/rawdata/dtc/` | `obdex_generic.min.json` *(primary)*<br>`mytrile_obd_trouble_codes.csv` *(MIT fallback)* | JSON array (`.en` localized)<br>Headerless CSV (2 cols) | 9,533<br>3,071 | `manifest.json` | [dtc-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dtc-dataset-skeletion.md) |
| `dataset/rawdata/epa/` | `vehicles.csv.zip` | Headered CSV (84 cols) | 50,744 (MY 1984–2027) | `manifest.json` | [epa-dataset-skeletion.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/epa-dataset-skeletion.md) |
| **Runtime API** | NHTSA vPIC VIN Decoder (`DecodeVinValues`) | JSON REST API (154 fields) | Online / Batch (≤50) | — | [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md#L269-L273) |

---

## 2. Unified Database Schema Diagrams

### 2.1 Bronze / Staging Layer (Raw Source Tables & Enrichment Joins)

```mermaid
erDiagram
    FLAT_RCL_POST_2010 {
        bigint RECORD_ID PK "Unique raw row ID"
        varchar CAMPNO FK "9-char NHTSA Campaign ID (24V031000)"
        varchar MAKETXT "Vehicle Make"
        varchar MODELTXT "Vehicle Model"
        varchar YEARTXT "Model Year (drop 9999)"
        varchar COMPNAME "Component Hierarchy"
        varchar RCLTYPECD "Filter: V only"
        varchar MFR_COMP_PTNO "OEM Part Number"
        varchar DO_NOT_DRIVE "Yes / No"
        varchar PARK_OUTSIDE "Yes / No"
    }

    DOT_RECALLS_6AXG_EPIM {
        varchar NHTSA_ID PK "9-char Campaign ID"
        varchar SUBJECT "Recall Headline"
        varchar RECALL_LINK "Official NHTSA URL"
        float COMPLETION_RATE_PCT "Latest Remedy %"
    }

    FLAT_RCL_QRTLY_RPTS {
        varchar CAMPNO PK,FK "9-char Campaign ID"
        int RPTNO PK "Quarterly Report Seq"
        varchar RPTQTR "YYYY-Q"
        bigint INVOLVED "Population"
        bigint TTLREMEDIED "Remedied Count"
    }

    COMPLAINTS_RECEIVED {
        varchar CMPLID PK "Mutable NHTSA seq ID"
        varchar ODINO "True Complaint Key (fan-in)"
        varchar MAKETXT "Make"
        varchar MODELTXT "Model"
        varchar YEARTXT "Model Year"
        varchar PROD_TYPE "Filter: V before dedup"
        varchar COMPDESC "Component"
        varchar FAILDATE "Incident Date"
        varchar LDATE "Received Date (fallback)"
        int MILES "0 / 1..500k / null"
        text CDESCR "Narrative (QUOTE_NONE + PII redact)"
    }

    TSBS_RECEIVED {
        bigint RECORD_SEQ PK "Row sequence"
        varchar NHTSA_ID_NUMBER "Group Key (collapses 34.65x)"
        varchar TSB_DOC_ID "OEM Bulletin ID"
        varchar COMM_TYPE "Communication Type"
        varchar MAKETXT "Make"
        varchar MODELTXT "Model"
        varchar YEARTXT "Model Year (drop 9999)"
        varchar COMPNAME "NHTSA Components"
        text SUMMARY "Bulletin Summary"
    }

    FLAT_INV {
        varchar ACTION_NUMBER PK "NHTSA Action Number (e.g. PE24001)"
        varchar MAKE PK "Make"
        varchar MODEL PK "Model"
        varchar YEAR PK "Model Year (drop 9999)"
        varchar COMPNAME PK "Component"
        varchar CAMPNO PK "6-char or 9-char Linked Recall"
        varchar ODATE "Open Date"
        varchar CDATE "Close Date (null = OPEN)"
        text SUMMARY "Summary (35.86% ALL-CAPS)"
    }

    OBDEX_GENERIC_JSON {
        varchar code PK "SAE J2012 Code (e.g. P0301)"
        varchar category "Code Category"
        text title_en "English Title"
        text description_en "English Description"
        varchar_array affected_components "Component keywords"
        varchar_array related_codes "Related DTC codes"
    }

    MYTRILE_DTC_CSV {
        varchar code PK "Fallback P0xxx Code"
        text description "Short Description"
    }

    EPA_VEHICLES_CSV {
        int id PK "EPA Vehicle Record ID"
        varchar make "OEM Make"
        varchar model "Raw Trim Model"
        varchar baseModel "Canonical Join Model"
        int year "Model Year"
        varchar atvType "EV Guard (EV / Hybrid / Plug-in)"
        int cylinders "Nullable for EV/FCEV"
        float displ "Nullable for EV/FCEV"
        varchar evMotor "EV Motor Spec"
        varchar drive "Drive Type"
        varchar fuelType1 "Primary Fuel"
        int comb08 "Combined MPG"
    }

    FLAT_RCL_POST_2010 }o--o| DOT_RECALLS_6AXG_EPIM : "LEFT JOIN on CAMPNO = NHTSA_ID"
    FLAT_RCL_POST_2010 }o--o{ FLAT_RCL_QRTLY_RPTS : "LEFT JOIN on CAMPNO (MAX RPTNO)"
    FLAT_INV }o--o| FLAT_RCL_POST_2010 : "Normalized CAMPNO (24V031 -> 24V-031)"
    OBDEX_GENERIC_JSON |o--o| MYTRILE_DTC_CSV : "MIT Fallback on code"
```

### 2.2 Silver & Gold Canonical Layer (Knowledge Graph + Qdrant Hybrid Search)

```mermaid
erDiagram
    NODES_MANUFACTURER {
        varchar mfr_id PK "Canonical OEM (e.g. FORD)"
        varchar name_canonical "Display OEM Name"
        varchar_array raw_aliases "Raw OEM alias strings"
    }

    NODES_VEHICLE {
        varchar vehicle_key PK "MAKE|MODEL|YEAR (e.g. FORD|F-150|2022)"
        varchar make FK "-> NODES_MANUFACTURER.mfr_id"
        varchar model "Canonical Model"
        int year "Model Year (2018-2026)"
        varchar_array vclasses "Aggregated EPA VClass[]"
        varchar_array fuel_types "Aggregated EPA fuelType1[]"
        varchar_array drive_types "Aggregated EPA drive[]"
        varchar_array powertrain_signatures "Distinct EPA signatures[]"
        int mpg_comb_min "Min Combined MPG"
        int mpg_comb_max "Max Combined MPG"
        boolean is_ev_available "Any EV trim exists"
    }

    NODES_COMPONENT {
        varchar component_id PK "L1 or L1__L2"
        varchar name_canonical "Normalized Component"
        varchar l1_category "Top-level System"
        varchar l2_subcategory "Nullable Sub-system"
    }

    NODES_RECALL {
        varchar campaign_id PK "Canonical YY[VECT]-NNN (24V-031)"
        varchar campaign_id_9 UK "9-char NHTSA ID (24V031000)"
        varchar mfg_camp_no "OEM Campaign Number"
        date report_date "RCDATE"
        bigint units_affected "MAX(POTAFF)"
        varchar influenced_by "MFR / ODI / OVSC"
        boolean do_not_drive "Urgent Advisory"
        boolean park_outside "Urgent Advisory"
        float completion_rate_pct "From DOT CSV"
        varchar recall_link "Clickable NHTSA URL"
        text defect_summary "DESC_DEFECT"
        text consequence "CONEQUENCE_DEFECT"
        text remedy "CORRECTIVE_ACTION"
        varchar_array mfr_part_numbers "MFR_COMP_PTNO[]"
    }

    NODES_INVESTIGATION {
        varchar action_number PK "e.g. PE24001"
        varchar inv_type "Derived prefix (PE/EA/RQ/DP/...)"
        varchar status "OPEN if CDATE null else CLOSED"
        date open_date "ODATE"
        date close_date "CDATE"
        varchar subject "SUBJECT"
    }

    NODES_TSB {
        varchar nhtsa_id PK "NHTSA ID Number"
        varchar tsb_doc_id "OEM Document ID"
        varchar comm_type "Communication Type"
        date date_added "Date Added to File"
        date mfr_comm_date "Mfr Communication Date"
        varchar mfr_campaign_sw_id "Internal Campaign / SW Version"
        varchar pdf_url "Deterministic NHTSA PDF URL"
        text summary_short "Concise Summary"
    }

    NODES_DTC {
        varchar code PK "SAE J2012 Code (e.g. P0301)"
        varchar title "OBDex title.en"
        text description "OBDex description.en"
        varchar system "Derived char 1 (Powertrain/Chassis/Body/Network)"
        varchar scope "Derived char 2 (Generic/OEM)"
        varchar subsystem "Derived char 3 (Ignition/Fuel/EV/...)"
        varchar_array affected_components "OBDex components[]"
        varchar_array symptoms "OBDex symptoms[]"
    }

    SILVER_COMPLAINTS {
        varchar odino PK "Deduplicated NHTSA ODINO"
        varchar vehicle_key FK "-> NODES_VEHICLE.vehicle_key"
        varchar_array cmpl_ids "Source CMPLIDs[]"
        varchar_array component_ids "Mapped component_ids[]"
        int event_date "FAILDATE fallback LDATE (YYYYMMDD)"
        int miles "Null / 0 / 1..500000"
        boolean mileage_valid "True iff 1..500000"
        boolean crash_flag "CRASH == Y"
        boolean fire_flag "FIRE == Y"
        boolean medical_attn "MEDICAL_ATTN == Y"
        boolean vehicles_towed "VEHICLES_TOWED_YN == Y"
        varchar state_of_incident "2-letter state"
        varchar vehicle_operator "Autonomous fleet operator"
        text cdescr_redacted "2-stage PII-redacted text"
        varchar_array extracted_dtc_codes "Regex DTCs from CDESCR"
        varchar_array extracted_campaign_ids "Regex Recalls from CDESCR"
    }

    EDGES_MFR_VEHICLE {
        varchar mfr_id PK,FK "-> NODES_MANUFACTURER"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE"
    }

    EDGES_VEHICLE_POWERTRAIN {
        varchar vehicle_a PK,FK "-> NODES_VEHICLE (vehicle_a < vehicle_b)"
        varchar vehicle_b PK,FK "-> NODES_VEHICLE"
        varchar shared_signature PK "Shared powertrain tuple"
        varchar powertrain_kind "ice_hybrid | ev"
    }

    EDGES_VEHICLE_DEFECT_STATS {
        varchar vehicle_key PK,FK "-> NODES_VEHICLE"
        varchar component_id PK,FK "-> NODES_COMPONENT (excl UNKNOWN)"
        int complaint_count "Distinct ODINOs (2020-2026)"
        int crash_count "Sum crash ODINOs"
        int fire_count "Sum fire ODINOs"
        int injury_count "Sum injured"
        int death_count "Sum deaths"
        int towed_count "Sum towed"
        int medical_attn_count "Sum medical_attn"
        float avg_mileage_valid "Avg where mileage_valid=True"
        int latest_complaint_date "MAX(event_date)"
    }

    EDGES_RECALL_VEHICLE {
        varchar campaign_id PK,FK "-> NODES_RECALL"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE"
    }

    EDGES_RECALL_COMPONENT {
        varchar campaign_id PK,FK "-> NODES_RECALL"
        varchar component_id PK,FK "-> NODES_COMPONENT"
    }

    EDGES_INV_VEHICLE {
        varchar action_number PK,FK "-> NODES_INVESTIGATION"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE"
    }

    EDGES_INV_COMPONENT {
        varchar action_number PK,FK "-> NODES_INVESTIGATION"
        varchar component_id PK,FK "-> NODES_COMPONENT"
    }

    EDGES_INV_RECALL {
        varchar action_number PK,FK "-> NODES_INVESTIGATION"
        varchar campaign_id PK,FK "-> NODES_RECALL"
    }

    EDGES_TSB_VEHICLE {
        varchar nhtsa_id PK,FK "-> NODES_TSB"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE"
    }

    EDGES_TSB_COMPONENT {
        varchar nhtsa_id PK,FK "-> NODES_TSB"
        varchar component_id PK,FK "-> NODES_COMPONENT"
    }

    EDGES_DTC_COMPONENT {
        varchar code PK,FK "-> NODES_DTC"
        varchar component_id PK,FK "-> NODES_COMPONENT"
        varchar mapping_method "sae_taxonomy | keyword"
        float confidence "Mapping confidence"
    }

    QDRANT_POINTS {
        uuid point_id PK "uuid5(DNS, {doc_type}:{source_id}:{chunk_idx})"
        varchar doc_type "recall | tsb | complaint | investigation | dtc"
        varchar source_authority "official_safety | dealer_bulletin | owner_report | diagnostic_ref"
        varchar source_id "campaign_id | nhtsa_id | odino | action_number | code"
        varchar parent_id "Parent doc ID for multi-chunk reconstruction"
        varchar_array makes "Indexed keyword[]"
        varchar_array models "Indexed keyword[]"
        int_array years "Indexed integer[]"
        varchar_array vehicle_keys "Indexed keyword[] -> NODES_VEHICLE"
        varchar_array component_l1s "Indexed keyword[]"
        varchar_array component_ids "Indexed keyword[] -> NODES_COMPONENT"
        varchar_array campaign_ids "Indexed keyword[] -> NODES_RECALL"
        varchar_array dtc_codes "Indexed keyword[] -> NODES_DTC"
        boolean crash_flag "Indexed bool"
        boolean fire_flag "Indexed bool"
        boolean do_not_drive "Indexed bool"
        boolean park_outside "Indexed bool"
        int event_date "Indexed integer (YYYYMMDD)"
        varchar source_url "Recall link or TSB PDF URL"
        text text "Grounded passage for LLM & UI"
    }

    NODES_MANUFACTURER ||--o{ EDGES_MFR_VEHICLE : "PRODUCES"
    NODES_VEHICLE ||--o{ EDGES_MFR_VEHICLE : "PRODUCED_BY"
    NODES_VEHICLE ||--o{ EDGES_VEHICLE_POWERTRAIN : "SHARES_POWERTRAIN_WITH"
    NODES_VEHICLE ||--o{ EDGES_VEHICLE_DEFECT_STATS : "HAS_DEFECT_STATS"
    NODES_COMPONENT ||--o{ EDGES_VEHICLE_DEFECT_STATS : "DEFECT_STATS_FOR"
    SILVER_COMPLAINTS }o--|| NODES_VEHICLE : "REPORTS_ON"
    SILVER_COMPLAINTS }o--o{ EDGES_VEHICLE_DEFECT_STATS : "AGGREGATES_INTO"

    NODES_RECALL ||--o{ EDGES_RECALL_VEHICLE : "AFFECTS"
    NODES_VEHICLE ||--o{ EDGES_RECALL_VEHICLE : "AFFECTED_BY"
    NODES_RECALL ||--o{ EDGES_RECALL_COMPONENT : "TARGETS_COMPONENT"
    NODES_COMPONENT ||--o{ EDGES_RECALL_COMPONENT : "TARGETED_BY"

    NODES_INVESTIGATION ||--o{ EDGES_INV_VEHICLE : "INVESTIGATES"
    NODES_VEHICLE ||--o{ EDGES_INV_VEHICLE : "INVESTIGATED_BY"
    NODES_INVESTIGATION ||--o{ EDGES_INV_COMPONENT : "FOCUSES_ON"
    NODES_COMPONENT ||--o{ EDGES_INV_COMPONENT : "FOCUSED_ON_BY"
    NODES_INVESTIGATION ||--o{ EDGES_INV_RECALL : "LED_TO"
    NODES_RECALL ||--o{ EDGES_INV_RECALL : "TRIGGERED_BY"

    NODES_TSB ||--o{ EDGES_TSB_VEHICLE : "APPLIES_TO"
    NODES_VEHICLE ||--o{ EDGES_TSB_VEHICLE : "APPLIED_TO_BY"
    NODES_TSB ||--o{ EDGES_TSB_COMPONENT : "ADDRESSES_COMPONENT"
    NODES_COMPONENT ||--o{ EDGES_TSB_COMPONENT : "ADDRESSED_BY"

    NODES_DTC ||--o{ EDGES_DTC_COMPONENT : "MAPS_TO_COMPONENT"
    NODES_COMPONENT ||--o{ EDGES_DTC_COMPONENT : "MAPPED_FROM_DTC"

    NODES_RECALL ||--o{ QDRANT_POINTS : "doc_type=recall"
    NODES_TSB ||--o{ QDRANT_POINTS : "doc_type=tsb"
    SILVER_COMPLAINTS ||--o| QDRANT_POINTS : "doc_type=complaint (filtered)"
    NODES_INVESTIGATION ||--o{ QDRANT_POINTS : "doc_type=investigation"
    NODES_DTC ||--|| QDRANT_POINTS : "doc_type=dtc"
```

---

## 3. Master Cross-Datasource Joins & Key Normalization Catalog

### 3.1 Bronze → Silver Ingestion, Fan-in & Enrichment Joins

| Join ID | Left Source | Right Source | Join / Transform Type | Condition & Key Normalization | Purpose & Verified Impact |
|---|---|---|---|---|---|
| **B1** | `FLAT_RCL_POST_2010` *(filtered `RCLTYPECD='V'`, grouped by `CAMPNO`)* | `DOT_RECALLS_6AXG_EPIM` | `LEFT JOIN` | `TRIM(UPPER(r.CAMPNO)) = TRIM(UPPER(d."NHTSA ID"))` | Adds `subject`, `completion_rate_pct`, and `recall_link` (100% match on vehicle recalls). |
| **B2** | `FLAT_RCL_POST_2010` *(grouped by `CAMPNO`)* | `FLAT_RCL_QRTLY_RPTS` *(deduped to `MAX(RPTNO)`)* | `LEFT JOIN` *(optional)* | `TRIM(UPPER(r.CAMPNO)) = TRIM(UPPER(q.CAMPNO))` | Historical quarterly remedy progress (78.9% vehicle `CAMPNO` coverage). |
| **B3** | `COMPLAINTS_RECEIVED` *(filtered `PROD_TYPE='V'`)* | `SILVER_COMPLAINTS` | Fan-in `GROUP BY` | `GROUP BY TRIM(ODINO)` | Collapses 34.12% multi-component rows per complaint; prevents Tire/Equipment collisions before dedup. |
| **B4** | `TSBS_RECEIVED` *(drop `YEARTXT='9999'`)* | `NODES_TSB` | Fan-in `GROUP BY` | `GROUP BY TRIM(NHTSA_ID_NUMBER)` | Collapses 34.65× fan-out; preserves multi-make arrays (14.8% multi-make TSBs) and deterministic `pdf_url`. |
| **B5** | `FLAT_INV` *(drop `YEAR='9999'`)* | `NODES_INVESTIGATION` | Fan-in `GROUP BY` | `GROUP BY TRIM(UPPER(NHTSA_ACTION_NUMBER))` | Collapses ~28.8× fan-out; derives `inv_type` from prefix and `status` from `CDATE` nullability. |
| **B6** | `OBDEX_GENERIC_JSON` | `MYTRILE_DTC_CSV` | Fallback `LEFT JOIN` | `UPPER(TRIM(code))` | Primary 9,533 SAE J2012 codes (`.en` localized); `mytrile` retained only as MIT fallback. |
| **B7** | `EPA_VEHICLES_CSV` | `NODES_VEHICLE` | Canonical Aggregation | `canonical_make(make) + baseModel + EV guard (atvType == 'EV') + year` | Rolls up multi-powertrain specs (70.4% of vehicles have >1 powertrain) into `NODES_VEHICLE` arrays; prevents `BLAZER EV`/`EQUINOX EV`/`SILVERADO EV` collisions with ICE models. |

### 3.2 Silver → Gold Cross-Dataset Graph & Vector Joins

| Join ID | Left Table | Right Table | Edge / Target | Join Condition & Normalization | Purpose & Verified Impact |
|---|---|---|---|---|---|
| **G1** | `NODES_MANUFACTURER` | `NODES_VEHICLE` | `EDGES_MFR_VEHICLE` (`PRODUCES`) | `m.mfr_id = v.make` | Links 8 canonical OEMs to ~800–1,200 canonical vehicles. |
| **G2** | `SILVER_COMPLAINTS` *(2020–2026)* | `NODES_VEHICLE` & `NODES_COMPONENT` | `EDGES_VEHICLE_DEFECT_STATS` (`HAS_DEFECT_STATS`) | `GROUP BY vehicle_key, component_id` over exploded `component_ids[]`, excluding `UNKNOWN OR OTHER` | Keeps Neo4j under free-tier cap by storing pre-aggregated complaint rollups rather than 400k raw complaint nodes. |
| **G3** | `NODES_RECALL` | `NODES_VEHICLE` & `NODES_COMPONENT` | `EDGES_RECALL_VEHICLE` (`AFFECTS`)<br>`EDGES_RECALL_COMPONENT` (`TARGETS_COMPONENT`) | Explode `affected_vehicle_keys[]` and `component_ids[]` | Connects recalls to affected vehicles and target components. |
| **G4** | `NODES_INVESTIGATION` | `NODES_VEHICLE` & `NODES_COMPONENT` | `EDGES_INV_VEHICLE` (`INVESTIGATES`)<br>`EDGES_INV_COMPONENT` (`FOCUSES_ON`) | Explode `affected_vehicle_keys[]` and `component_ids[]` | Connects NHTSA investigations to vehicles and components. |
| **G5** | `NODES_INVESTIGATION` | `NODES_RECALL` | `EDGES_INV_RECALL` (`LED_TO`) | `normalize_campaign_id(inv.CAMPNO) = r.campaign_id` (`24V031` & `24V031000` → `24V-031`) | **Critical fix:** lifts PoC `INV → RCL` join rate from **28.6% → 100.0%**. |
| **G6** | `NODES_TSB` | `NODES_VEHICLE` & `NODES_COMPONENT` | `EDGES_TSB_VEHICLE` (`APPLIES_TO`)<br>`EDGES_TSB_COMPONENT` (`ADDRESSES_COMPONENT`) | Explode `affected_vehicle_keys[]` and `component_ids[]` | Connects deduplicated TSBs to vehicles and components. |
| **G7** | `NODES_DTC` | `NODES_COMPONENT` | `EDGES_DTC_COMPONENT` (`MAPS_TO_COMPONENT`) | Deterministic SAE J2012 subsystem taxonomy + OBDex `affected_components[]` keyword match | Bridges OBD-II diagnostic codes to NHTSA component hierarchy with `mapping_method` & `confidence`. |
| **G8a** | `EPA_VEHICLES_CSV` *(ICE/Hybrid)* | `EPA_VEHICLES_CSV` *(ICE/Hybrid)* | `EDGES_VEHICLE_POWERTRAIN` (`SHARES_POWERTRAIN_WITH`) | `(make, cylinders, displ, fuelType1, drive)` where `cylinders IS NOT NULL AND displ IS NOT NULL`, `model_a != model_b`, `abs(year_a - year_b) <= 2`, `vehicle_a < vehicle_b` | Discovers cross-model shared ICE/Hybrid powertrains (~3,930 undirected edges) without false EV matches. |
| **G8b** | `EPA_VEHICLES_CSV` *(EV, optional)* | `EPA_VEHICLES_CSV` *(EV, optional)* | `EDGES_VEHICLE_POWERTRAIN` (`SHARES_POWERTRAIN_WITH`) | `(make, fuelType1='Electricity', evMotor, drive)` where `evMotor IS NOT NULL`, `model_a != model_b`, `abs(year_a - year_b) <= 2`, `vehicle_a < vehicle_b` | Safe EV platform sharing (avoids 249 false cross-platform EV edges). |
| **G9** | `SILVER_COMPLAINTS` *(narrative `CDESCR`)* | `NODES_DTC` & `NODES_RECALL` | Qdrant payload `dtc_codes[]` & `campaign_ids[]` | Regex extraction from `CDESCR` validated against `NODES_DTC.code` (7.3k+ hits) and normalized `NODES_RECALL.campaign_id` (21.3k+ hits) | Enables exact hybrid filtering & BM25 retrieval when owners cite DTCs or recalls in complaints. |
| **G10** | `QDRANT_POINTS` | All 7 Graph Node Tables | Logical Cross-Store FKs | `source_id`/`parent_id`, `vehicle_keys[]`, `component_ids[]`, `campaign_ids[]`, `dtc_codes[]` | 100% referential integrity verified by §7 Quality Gate before indexing. |
| **R1** | Runtime **vPIC VIN Decoder** | `NODES_VEHICLE` & `QDRANT_POINTS` | Online Query Resolution | Route `(Make, Model + Series, ModelYear)` through shared §3.3 canonicalizer → `vehicle_key` | Aligns live 17-char VIN lookups 1-to-1 with both Neo4j and Qdrant. |

---

## 4. Shared Canonical Keys & Store Constraints

| Key | Format / Derivation | Owning Table | Neo4j / Qdrant Index |
|---|---|---|---|
| `mfr_id` | Uppercase canonical OEM (`FORD`, `TOYOTA`, …) | `NODES_MANUFACTURER` | Neo4j `UNIQUE` constraint |
| `vehicle_key` | `"{MAKE}\|{MODEL}\|{YEAR}"` (e.g. `FORD\|F-150\|2022`) | `NODES_VEHICLE` | Neo4j `UNIQUE` + `(make, model, year)` index; Qdrant `keyword[]` |
| `component_id` | `L1` if `L2` is null, else `L1__L2` (snake/upper) | `NODES_COMPONENT` | Neo4j `UNIQUE` + `(l1_category)` index; Qdrant `keyword[]` |
| `campaign_id` | `YY[VECT]-NNN` (e.g. `24V-031`; `campaign_id_9 = 24V031000`) | `NODES_RECALL` | Neo4j `UNIQUE` + `(do_not_drive, park_outside)` index; Qdrant `keyword[]` |
| `action_number` | Normalized NHTSA action ID (e.g. `PE24001`) | `NODES_INVESTIGATION` | Neo4j `UNIQUE` constraint |
| `nhtsa_id` | Numeric string `NHTSA ID Number` | `NODES_TSB` | Neo4j `UNIQUE` constraint |
| `code` | Uppercase SAE J2012 code (e.g. `P0301`) | `NODES_DTC` | Neo4j `UNIQUE` constraint; Qdrant `keyword[]` |
| `odino` | NHTSA complaint reference number | `SILVER_COMPLAINTS` | Qdrant `source_id` (`doc_type="complaint"`) |
| `point_id` | `uuid5(NAMESPACE_DNS, f"{doc_type}:{source_id}:{chunk_idx}")` | `QDRANT_POINTS` | Qdrant Point PK (100% idempotent upserts) |
