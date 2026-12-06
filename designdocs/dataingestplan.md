# AutomotiveRAG — Offline Data Ingestion & Preparation Plan

> **Scope:** Layer 4 (Verified Data Sources & Offline Medallion Pipeline)  
> **Status:** Schema-Verified Design Plan (Audited against live NHTSA ODI, DOT Open Data, EPA, vPIC, and OBDex sources on 2026-12-04)  
> **Execution Model:** Offline batch pipeline (local / CI / scheduled job — not deployed on Vercel). Produces versioned, immutable **Gold Data Products** (Parquet/JSONL) that can be pulled and indexed idempotently into **Qdrant Cloud** (Hybrid Search) and **Neo4j Aura / Memgraph** (Knowledge Graph).

---

## 1. Architecture Overview

The pipeline follows a **Medallion Architecture (Bronze → Silver → Gold)** so both the **Hybrid Search Store (Qdrant)** and the **Knowledge Graph (Neo4j/Memgraph)** are built from one shared, canonically resolved Silver layer. This guarantees 1-to-1 ID alignment across vector retrieval, graph traversal, and live vPIC VIN decoding.

```mermaid
flowchart LR
    subgraph Sources["Verified Public Sources"]
        S1["NHTSA Recalls: FLAT_RCL_POST_2010.zip + Qrtly Rpts"]
        S2["NHTSA Complaints: COMPLAINTS_RECEIVED_*.zip"]
        S3["NHTSA TSBs: TSBS_RECEIVED_*.zip"]
        S4["NHTSA Investigations: FLAT_INV.zip"]
        S5["OBDex generic.min.json (9,533 DTCs)"]
        S6["EPA vehicles.csv.zip (84 cols)"]
        S7["vPIC VIN API (Runtime + Optional Batch)"]
    end

    subgraph Bronze["Bronze Layer (Immutable Raw)"]
        B1["Raw Archives + manifest.json (SHA-256)"]
    end

    subgraph Silver["Silver Layer (Cleaned & Canonical Parquet)"]
        C1["Headerless TSV Parse (QUOTE_NONE) + Scope & PROD_TYPE='V' Filter"]
        C2["Canonical Entity Resolution (Make, Model, Component, Campaign ID)"]
        C3["Fan-in Dedup (ODINO, CAMPNO, NHTSA_ID, ACTION_NUM)"]
        C4["Conditional Smart Casing + 2-Stage PII Redaction + Audit"]
        C1 --> C2 --> C3 --> C4
    end

    subgraph Gold1["Track 1: Hybrid Search Gold"]
        G1A["Doc-Type-Aware Chunking + Context Headers"]
        G1B["Dense Embeddings + Sparse BM25 Enrichment"]
        G1C["qdrant_points.parquet + Array Payload Indexes"]
        G1A --> G1B --> G1C
    end

    subgraph Gold2["Track 2: Graph Gold"]
        G2A["Canonical Node Tables (7 Labels)"]
        G2B["Edge Tables + Defect Rollup Stats"]
        G2C["Normalized Joins (INV->RCL, DTC->Comp, Guarded EPA Powertrain)"]
        G2A --> G2B --> G2C
    end

    subgraph Gates["Automated Quality Gates"]
        Q1["PII Zero-Leakage | Referential Integrity | Free-Tier Budget"]
    end

    Sources --> Bronze --> Silver
    Silver --> Gold1 --> Gates
    Silver --> Gold2 --> Gates
    Gates --> VDB["Qdrant Cloud (Hybrid Collection)"]
    Gates --> GDB["Neo4j Aura / Memgraph"]
```

---

## 2. Verified Data Sources & PoC Scoping

### 2.1 Verified Source Inventory (Exact URLs, Formats & Real-World Quirks)

| Dataset | Exact Verified Source URL(s) | Verified Format & Schema | Key Quirks Discovered in Audit |
|---|---|---|---|
| **NHTSA Recalls** (Primary) | `https://static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_POST_2010.zip` (14 MB)<br>Spec: `RCL.txt` (updated May 2025) | Headerless TSV (`\t`), **29 cols**, `YYYYMMDD` dates | No single `FLAT_RCL.zip` exists. Mixes `RCLTYPECD` (`V`, `E`, `C`, `T`) — must filter `V`. Col 21 spelled `CONEQUENCE_DEFECT` (missing `S`). Includes **May 2025 safety flags** (`DO_NOT_DRIVE`, `PARK_OUTSIDE`), OEM part numbers (`MFR_COMP_PTNO`), and 6,000-char `DESC_DEFECT`/`CORRECTIVE_ACTION`. |
| **NHTSA Recall Completion & Links** *(Optional Enrichment)* | `https://static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_Qrtly_Rpts.zip` (1 MB, 13 cols) and/or DOT Open Data CSV `https://data.transportation.gov/d/6axg-epim` (30.5k rows, 15 cols) | Headerless TSV (Qrtly Rpts) / Headered CSV (DOT) | DOT CSV has **no Make/Model/Year columns** (cannot replace ODI flat file), but left-joining on `CAMPNO` adds `completion_rate_pct`, `subject`, and clickable `recall_link` URLs. |
| **NHTSA Complaints** | `https://static.nhtsa.gov/odi/ffdd/cmpl/COMPLAINTS_RECEIVED_2025-2026.zip` (44 MB) + `2020-2024.zip` (72 MB)<br>Spec: `CMPL.txt` (updated Apr 2026) | Headerless TSV (`\t`), **51 cols** (incl. `STATE_OF_INCIDENT`, `VEHICLE_OPERATOR`), UTF-8 | **1,341 ragged double quotes** in `CDESCR` → MUST parse with `quoting=QUOTE_NONE`. **`ODINO`** (not mutable `CMPLID`) is the true complaint key (34.12% span 2–7 rows). Mixes `PROD_TYPE` (`V`/`T`/`E`/`C`). `MILES` is **85.3% null**. `VIN` col is already 11-char truncated, but `CDESCR` still contains real PII (phones, emails, 17-char VINs, names). 99% of 2025–2026 narratives are already mixed-case. |
| **NHTSA TSBs** *(Manufacturer Comms)* | `https://static.nhtsa.gov/odi/ffdd/tsbs/TSBS_RECEIVED_2015-2019.zip` (31 MB), `2020-2024.zip` (30 MB), `2025-2026.zip` (13 MB)<br>Spec: `TSBS.txt` (updated Sep 2026) | Headerless TSV (`\t`), **14 cols** | `FLAT_TSBS.zip` is **404**. **Exclude `MFR_COMMS_RECEIVED_*.zip`** (lossy 5-col CSV that drops dates, components, OEM bulletin IDs, and communication types). No `MFR_NAME` col; 34.65x fan-out; 14.8% span multiple Makes. Official PDF URL is deterministic: `https://static.nhtsa.gov/odi/tsbs/{YYYY}/MC-{NHTSA_ID}-0001.pdf`. |
| **NHTSA Investigations** | `https://static.nhtsa.gov/odi/ffdd/inv/FLAT_INV.zip` (4.2 MB)<br>Spec: `INV.txt` | Headerless TSV (`\t`), **11 cols** | No `INVTYPE` or `STATUS` cols — derive `inv_type` from `NHTSA ACTION NUMBER` prefix (11 types: `PE`, `EA`, `RQ`, `DP`, `AQ`, `SQ`, `EQ`, etc.) and `status` from `CDATE` nullability. **CRITICAL:** Post-2015 `CAMPNO` is 6-char (`24V031`) vs Recalls' 9-char (`24V031000`); raw join fails on **71.4%** of PoC links unless normalized! 35.86% of `SUMMARY` are ALL-CAPS; max 5,902 chars. |
| **OBD-II DTCs** | Primary: `https://foerbsnavi.github.io/OBDex/generic.min.json` (31.7 MB → ~4 MB `.en` only)<br>MIT Fallback: `https://raw.githubusercontent.com/mytrile/obd-trouble-codes/master/obd-trouble-codes.csv` (3,071 rows, headerless 2-col) | JSON array (**9,533** SAE J2012 generic codes with `title.en`, `description.en`, `affected_components[]`, `common_causes[]`, `symptoms[]`, `repair`, `related_codes[]`) | Neither dataset provides SAE J2012 `subsystem` directly — derive `system`, `scope`, and `subsystem` deterministically from code prefixes (`P0`/`P2`/`C0`/`B0`/`U0`). Warning: `mytrile` CSV omits all `P2`/`P3`/`C0`/`B0`/`U0` codes and its `.json` file is corrupted. |
| **EPA Vehicle Specs** | `https://fueleconomy.gov/feg/epadata/vehicles.csv.zip` (2.2 MB) | Headered CSV, **84 cols**, 50,744 rows (MY 1984–2027) | Raw `model` has trim/tire suffixes (2,056 strings) — join on **`baseModel`** (719 pairs) + EV guard (`atvType == "EV"`). **70.4%** of `(make, baseModel, year)` have multiple powertrains. EVs/FCEVs have blank `cylinders`/`displ` (335 rows). |
| **vPIC VIN Decoder API** | Single: `https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{VIN}?format=json`<br>Batch (≤50): `POST https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/` | JSON REST API (154 fields; ~57 populated on valid VINs) | Works on **11-char NHTSA VIN prefixes** (`ErrorCode: "6"`). `ErrorCode` is a comma-separated string (`"0"`, `"6"`, `"1,7,400"`) — don't reject `"6"` or `"1"` blindly; validate non-empty `Make`/`Model`/`ModelYear`. Missing fields return `""`, not `null`. `Model` is Title Case and may split `Series` (`Silverado` + `1500`). |

### 2.2 PoC Scope & Volume Control (Free-Tier Safe)
Our audit revealed that `COMPLAINTS_RECEIVED_2025-2026.zip` *alone* yields **58,375** unique in-scope `ODINO`s for MY 2018–2025 (plus `3,044` for MY 2026). Ingesting all 2020–2026 complaints unfiltered would yield **250k–400k+ ODINOs**, threatening Qdrant Cloud Free's 1 GB RAM cap.

- **Model Years:** `2018–2026` (drop `9999` and invalid years).
- **Target OEMs (8 high-volume makes):** `TOYOTA`, `HONDA`, `FORD`, `CHEVROLET`, `TESLA`, `HYUNDAI`, `KIA`, `SUBARU`.
- **Complaint Ingestion Window (Controlled Volume):**
  - Keep **100% of Recalls, Investigations, TSBs, DTCs, and EPA specs** in scope.
  - For **Complaints**: compute full `HAS_DEFECT_STATS` graph rollups across `2020–2026` received files, and index into Qdrant: **all crash/fire/injury/death complaints** (2020–2026) + **all recent complaints (`LDATE >= 20240101`)** — targeting **~75k–110k** high-signal complaint points in Qdrant!
- **Expected Gold Volumes:**
  - Complaints (Qdrant): ~75k–110k ODINOs
  - Recalls: ~1,500–2,500 campaigns
  - Investigations: ~114–150 actions
  - TSBs: ~15k–30k deduplicated bulletins
  - OBD-II DTCs: 9,533 codes (OBDex)
  - Canonical Vehicles: ~800–1,200

---

## 3. Shared Foundation: Bronze → Silver Processing

### 3.1 Bronze Layer (Raw Immutable Snapshots)
- Download raw archives into `data/bronze/<snapshot_date>/`.
- Generate `manifest.json` recording `source_url`, `downloaded_at`, `sha256`, `byte_size`, and raw line count.

### 3.2 Strict Parsing, Type Coercion & Product-Type Filtering
- **NHTSA TSV Parser Rule:** Always parse with `delimiter="\t"`, **`quoting=QUOTE_NONE`** (required for 1,341+ ragged quotes in `CDESCR`), UTF-8 decoding (with `cp1252` fallback for legacy pre-2021 chunks), and exact column-count assertion (`RCL=29`, `CMPL=51`, `TSB=14`, `INV=11`).
- **Vehicle-Only Filter (BEFORE Deduplication):**
  - Recalls: `RCLTYPECD == "V"`
  - Complaints: `PROD_TYPE == "V"` (prevents Tires/Equipment/`TBD_TEST`/Child Seats from colliding on multi-product `ODINO`s)
  - TSBs & Investigations: Drop `YEARTXT == "9999"` / blank years + enforce target OEM/model scope.
- **Dates & Numerics:**
  - Parse `YYYYMMDD` fields into ISO dates and integer `YYYYMMDD` sort keys.
  - Complaints `event_date`: `FAILDATE` (fallback `LDATE` if invalid).
  - Complaints `MILES`: treat empty (85.3%) or `> 500,000` as `null` with `mileage_valid: bool`; handle `0` separately from valid positive mileage (`1..500,000`).
  - Retain `MEDICAL_ATTN`, `VEHICLES_TOWED_YN`, `STATE_OF_INCIDENT`, and `VEHICLE_OPERATOR` (autonomous vehicle fleet flag, e.g., Waymo/Tesla/Zoox — not consumer PII).

### 3.3 Canonical Entity Resolution (Shared by Qdrant, Graph & Runtime vPIC)
All 7 sources — including runtime **vPIC VIN Decoder** outputs — pass through one deterministic canonicalizer:

| Entity | Normalization Rule | Examples |
|---|---|---|
| **Make / OEM** | Uppercase + OEM alias map | `FORD MOTOR COMPANY` → `FORD`, `KIA MOTOR` → `KIA`, `Honda (American Honda Motor Co.)` → `HONDA` |
| **Model** | Uppercase + punctuation/spacing normalization + EPA `baseModel` + EV-variant guard (`atvType == "EV"` for `BLAZER EV` / `EQUINOX EV` / `SILVERADO EV`) + vPIC `(Model + Series)` merge | `F150` / `F 150` → `F-150`, `CRV` → `CR-V`, vPIC `Silverado` + `Series: "1500"` → `SILVERADO 1500` |
| **Vehicle Key** | `"{MAKE}\|{MODEL}\|{YEAR}"` | `FORD\|F-150\|2022`, `TOYOTA\|CAMRY\|2023` |
| **Component** | Trim whitespace around `:`, parse 1–5 level hierarchy (`L1` always populated; `L2` nullable — 85.8% of complaints are L1-only). `component_id = L1` if L2 is null, else `L1__L2`. Flag `UNKNOWN OR OTHER` (9.9% of complaints) to exclude from noisy graph hubs. | `FORWARD COLLISION AVOIDANCE: WARNINGS` → `l1: FORWARD COLLISION AVOIDANCE`, `l2: WARNINGS`, `component_id: FORWARD_COLLISION_AVOIDANCE__WARNINGS` |
| **Campaign ID** | Normalize both 6-char (`FLAT_INV`: `24V031`) and 9-char (`FLAT_RCL`: `24V031000`) to canonical `campaign_id = "24V-031"` and `campaign_id_9 = "24V031000"` | Fixes **71.4% broken `INV → RCL` joins** (jumps PoC join rate from 28.6% → **100.0%**) |
| **Investigation Derived Fields** | Parse `inv_type` from `NHTSA ACTION NUMBER` alpha prefix (`PE`, `EA`, `RQ`, `DP`, `AQ`, `SQ`, `EQ`, `ID`, `C`, `TA`, `RP`); derive `status = "OPEN"` if `CDATE` is empty else `"CLOSED"` | `PE24001` (`CDATE=""`) → `inv_type: "PE"`, `status: "OPEN"` |
| **DTC Taxonomy (SAE J2012)** | Derive deterministically from code prefixes: char 1 (`P`/`C`/`B`/`U` → `system`), char 2 (`0`/`2`/`3` Generic vs `1` OEM → `scope`), char 3 on `P0`/`P2` (`1`/`2` Fuel/Air, `3` Ignition/Misfire, `4` Emissions, `5` Speed/Idle, `6` Computer, `7`/`8`/`9` Transmission, `A`/`B`/`C` Hybrid/EV → `subsystem`) | `P0301` → `Powertrain / Generic / Ignition-Misfire` |

### 3.4 Fan-in Deduplication
- **Complaints:** Filter `PROD_TYPE == "V"` first → group by **`ODINO`** (preserving `cmpl_ids[]` for provenance and aggregating `component_ids[]` and `component_l1s[]`).
- **Recalls:** Filter `RCLTYPECD == "V"` → group by canonical **`campaign_id`** → aggregate `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`, `component_ids[]`, `mfr_part_numbers[]`, `mfg_campaign_numbers[]`.
- **TSBs:** Group strictly by **`NHTSA ID Number`** (100% 1:1 with `TSB/Document ID`, `Summary`, `Communication Type`; eliminates 34.65x fan-out) → aggregate `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`, `component_ids[]`, and compute deterministic `pdf_url = https://static.nhtsa.gov/odi/tsbs/{YYYY}/MC-{NHTSA_ID}-0001.pdf`.
- **Investigations:** Group by **`NHTSA ACTION NUMBER`** → aggregate `affected_vehicle_keys[]`, `makes[]`, `models[]`, `years[]`, `component_ids[]`, and normalized `linked_campaign_ids[]`.

### 3.5 Conditional Smart Casing & 2-Stage PII Redaction
1. **Conditional Acronym-Preserving Smart Casing:** Apply ONLY when `uppercase_alpha_ratio > 0.80` (avoids mangling the 99% of 2025–2026 complaints that are already mixed-case, while cleanly fixing legacy pre-2021 complaints and the **35.86% ALL-CAPS Investigation summaries**). Whitelist automotive acronyms (`ABS`, `ESC`, `AWD`, `FWD`, `HVAC`, `OBD`, `VIN`, `SRS`, `LED`, `EV`, `ADAS`, `AEB`) and IDs (`P0301`, `24V-031`).
2. **Stage 1 — Deterministic Regex Redaction (on `CDESCR`):**
   - Emails → `[REDACTED_EMAIL]`
   - Phone numbers → `[REDACTED_PHONE]`
   - 17-char full VINs embedded in narrative → `[REDACTED_VIN]`
   - Street addresses / ZIP+4 / SSN-like patterns → `[REDACTED_ADDRESS]` / `[REDACTED_ID]`
3. **Stage 2 — NER Redaction (Microsoft Presidio / spaCy on `CDESCR`):**
   - Redact `PERSON` names → `[REDACTED_NAME]`; preserve states, highways, OEMs, and vehicle models.
   - Drop consumer `CITY` and `DEALER_TEL` from Gold/Qdrant text.
4. **Audit Artifact:** Emit `pii_redaction_report.json` with total narratives scanned, counts by entity type, and redacted samples.

---

## 4. Track 1: Prepare Data for Qdrant Hybrid Search

**Output Artifact:** `data/gold/qdrant/qdrant_points.parquet` (+ `collection_schema.json`)

### 4.1 Collection Design
- **Single Unified Collection:** `automotive_safety_v1` with `doc_type` and `source_authority` payload indexes.
- **Why unified:** Enables single-trip hybrid search across all 5 document types while allowing hard authority filtering (`source_authority == "official_safety"`) during remedy verification.

### 4.2 Document-Type-Aware Chunking & Contextual Headers

| `doc_type` | `source_authority` | Chunking Rule | Contextual Header Format |
|---|---|---|---|
| `recall` | `official_safety` | **1 atomic chunk** if ≤ 600 tokens; if > 600 tokens (common since May 2025 6,000-char expansion), split into **2 semantic chunks** (`defect_consequence` + `official_remedy`) linked by `parent_id = campaign_id`. Never split an official remedy mid-sentence. | `[RECALL {campaign_id} \| {makes} {models} ({year_range}) \| {component_l1s} \| {DND/ParkOutside flags if true}]` |
| `tsb` | `dealer_bulletin` | **1 atomic chunk** per `NHTSA ID Number` (99.2% ≤ 600 tokens). If > 600 tokens, sentence-boundary split with 80-token overlap + repeated header. | `[TSB #{nhtsa_id} \| Doc {tsb_doc_id} \| {comm_type} \| {makes} {models} ({year_range}) \| {component_l1s}]` |
| `complaint` | `owner_report` | **1 atomic chunk** per **`ODINO`** (~100% ≤ 500 tokens; max 2,048 chars). Omit mileage from header when `MILES` is null (85.3% of rows). | `[COMPLAINT #{odino} \| {year} {make} {model} \| {component_l1s} \| Crash:{Y/N} Fire:{Y/N}{ \| {mileage} mi if valid}]` |
| `investigation` | `official_safety` | **1 atomic chunk** if ≤ 600 tokens; if > 600 tokens (p95 = 3,032 chars, max 5,902 chars), sentence-boundary split with 80-token overlap + repeated header. | `[INVESTIGATION {action_num} ({inv_type}) \| Status: {status} \| Linked Recall: {campaign_ids}]` |
| `dtc` | `diagnostic_ref` | **1 atomic card** per code using OBDex `.en` fields (`title`, `description`, `affected_components`, `symptoms`, `common_causes`). | `[DTC {code} \| {system} / {subsystem} \| Mapped Component: {component_l1s}]` |

### 4.3 Dual-Vector Preparation (Dense + Sparse BM25)
1. **`dense` vector (Cosine similarity):** Embedded from `text_dense` (contextual header + cleaned natural language text).
2. **`sparse` vector (BM25 with Qdrant IDF modifier):** Generated via FastEmbed `Qdrant/bm25` from `text_sparse`.
   - **BM25 Exact-Token Enrichment:** Explicitly append exact identifier tokens to `text_sparse`:
     - Recalls: `campaign_id` + `campaign_id_9` (`24V-031 24V031000`), `MFGCAMPNO`, **`MFR_COMP_PTNO`** (OEM part numbers!), `FMVSS`.
     - TSBs: `NHTSA ID Number`, `TSB/Document ID`, `Mfr Internal Campaign ID/Software Version`.
     - Investigations: `NHTSA ACTION NUMBER` (with & without hyphen: `PE24001 PE24-001`), linked `campaign_ids`.
     - Complaints: Extracted DTC codes (`7.3k+` hits) and Recall IDs (`21.3k+` hits) mentioned inside `CDESCR`.
     - DTCs: `code` + `related_codes[]`.

### 4.4 Deterministic Point IDs & Array-Aware Payload Schema
- **Point ID:** `uuid5(NAMESPACE_DNS, f"{doc_type}:{source_id}:{chunk_index}")` (where `source_id` = `odino` for complaints, `campaign_id` for recalls, `nhtsa_id` for TSBs, `action_number` for investigations, `code` for DTCs) → **100% idempotent upserts**.
- **Indexed Payload Fields (Updated to Arrays where Multi-Valued):**

| Field | Type | Indexed? | Purpose |
|---|---|---|---|
| `doc_type` | `keyword` | Yes | Filter by `recall`, `tsb`, `complaint`, `investigation`, `dtc` |
| `source_authority` | `keyword` | Yes | Enforce safety guardrail (`official_safety` / `dealer_bulletin` / `owner_report` / `diagnostic_ref`) |
| `makes` | `keyword[]` | Yes | Multi-make support (14.8% of TSBs span multiple Makes) |
| `models` | `keyword[]` | Yes | Multi-model support across Recalls/TSBs/Investigations |
| `years` | `integer[]` | Yes | Multi-year filtering |
| `vehicle_keys` | `keyword[]` | Yes | Exact vehicle join key shared with Knowledge Graph & vPIC |
| `component_l1s` | `keyword[]` | Yes | Multi-component support (34.1% of complaints map to >1 component) |
| `component_ids` | `keyword[]` | Yes | Exact component join key shared with Knowledge Graph |
| `campaign_ids` | `keyword[]` | Yes | Exact recall lookup & Graph join (including recalls cited in complaints/investigations) |
| `dtc_codes` | `keyword[]` | Yes | Exact OBD-II code filter (on DTC cards + complaints mentioning DTCs) |
| `crash_flag` / `fire_flag` | `bool` | Yes | Severity filtering on complaints |
| `do_not_drive` / `park_outside` | `bool` | Yes | Urgent May 2025 NHTSA consumer safety advisories on recalls |
| `event_date` | `integer` | Yes | Recency filtering (`YYYYMMDD`) |
| `source_url` | `keyword` | No | Clickable citation link (`recall_link` or deterministic TSB `pdf_url`) |
| `parent_id` / `source_id` | `keyword` | No | Citation linking & parent chunk reconstruction |
| `text` | `string` | No | Grounded passage returned to LLM & UI citation drawer |

### 4.5 Qdrant Cloud Free Tier (1 GB RAM) Sizing
- **Target Point Count:** ~100k–145k points (controlled by complaint `LDATE` + severity filter).
- **Vector Compression:** Enable **Scalar Quantization (`int8`)** on `dense` vectors (`always_ram = true`).
- **Estimated Footprint (120k points @ 768-dim):** ~92 MB quantized dense + ~80–120 MB sparse BM25 + ~120–160 MB payload indexes & HNSW = **~300–375 MB** (well inside 1 GB Free Tier).

---

## 5. Track 2: Prepare Data for Graph Entity Mapping & Ingestion

**Output Artifacts:** `data/gold/graph/nodes/*.parquet` and `data/gold/graph/edges/*.parquet`

### 5.1 Graph Design Principle (Free-Tier & Performance Optimization)
Neo4j Aura Free caps at **200,000 nodes / 400,000 relationships**.
- **Rule:** Keep raw complaint narratives in Qdrant; represent complaint signals in the graph as **pre-aggregated statistical rollup edges** (`HAS_DEFECT_STATS`) between `:Vehicle` and `:Component`, excluding noisy `UNKNOWN OR OTHER` hubs.

### 5.2 Graph Schema Diagram

```mermaid
erDiagram
    MANUFACTURER ||--o{ VEHICLE : PRODUCES
    VEHICLE ||--o{ COMPONENT : HAS_DEFECT_STATS
    VEHICLE }o--o{ VEHICLE : SHARES_POWERTRAIN_WITH
    RECALL }o--o{ VEHICLE : AFFECTS
    RECALL }o--o{ COMPONENT : TARGETS_COMPONENT
    INVESTIGATION }o--o{ VEHICLE : INVESTIGATES
    INVESTIGATION }o--o{ COMPONENT : FOCUSES_ON
    INVESTIGATION }o--o{ RECALL : LED_TO
    TSB }o--o{ VEHICLE : APPLIES_TO
    TSB }o--o{ COMPONENT : ADDRESSES_COMPONENT
    DTC }o--o{ COMPONENT : MAPS_TO_COMPONENT
```

### 5.3 Node Tables (Gold Parquet Files — Updated for Verified Schemas)

| File | Node Label | Unique Key | Properties | Est. Rows |
|---|---|---|---|---|
| `nodes_manufacturer.parquet` | `:Manufacturer` | `mfr_id` | `name_canonical`, `raw_aliases[]` | ~8 |
| `nodes_vehicle.parquet` | `:Vehicle` | `vehicle_key` | `make`, `model`, `year`, `vclasses[]`, `fuel_types[]`, `drive_types[]`, `powertrain_signatures[]`, `mpg_comb_min`, `mpg_comb_max`, `is_ev_available` *(multi-valued EPA aggregation — 70.4% of vehicles have >1 powertrain!)* | ~800–1,200 |
| `nodes_component.parquet` | `:Component` | `component_id` | `name_canonical`, `l1_category`, `l2_subcategory` | ~150–250 |
| `nodes_recall.parquet` | `:Recall` | `campaign_id` | `campaign_id_9`, `mfg_camp_no`, `report_date`, `units_affected`, `influenced_by`, `do_not_drive`, `park_outside`, `completion_rate_pct`, `recall_link`, `defect_summary`, `consequence`, `remedy`, `mfr_part_numbers[]` | ~1,500–2,500 |
| `nodes_investigation.parquet` | `:Investigation` | `action_number` | `inv_type` (`PE`/`EA`/`RQ`/`DP`/`AQ`/...), `status` (`OPEN`/`CLOSED`), `open_date`, `close_date`, `subject` | ~114–150 |
| `nodes_tsb.parquet` | `:TSB` | `nhtsa_id` | `tsb_doc_id`, `comm_type`, `date_added`, `mfr_comm_date`, `mfr_campaign_sw_id`, `pdf_url`, `summary_short` | ~15k–30k |
| `nodes_dtc.parquet` | `:DTC` | `code` | `title`, `description`, `system`, `scope`, `subsystem`, `affected_components[]`, `symptoms[]` | 9,533 |

**Estimated Total:** ~27k–44k nodes (~14–22% of Neo4j Aura Free's 200k limit).

### 5.4 Edge Tables & Verified Cross-Dataset Mapping Logic

| File | Relationship | Mapping / Derivation Logic | Edge Properties |
|---|---|---|---|
| `edges_mfr_vehicle.parquet` | `(Manufacturer)-[:PRODUCES]->(Vehicle)` | Canonical `make` → `mfr_id` | — |
| `edges_vehicle_defect_stats.parquet` | `(Vehicle)-[:HAS_DEFECT_STATS]->(Component)` | `GROUP BY vehicle_key, component_id` over deduplicated `ODINO`s (`PROD_TYPE='V'`, excluding `UNKNOWN OR OTHER`). *Note: multi-component ODINOs increment each linked component; do not sum counts across edges for vehicle totals.* | `complaint_count`, `crash_count`, `fire_count`, `injury_count`, `death_count`, `towed_count`, `medical_attn_count`, `avg_mileage_valid`, `mileage_count`, `latest_complaint_date` |
| `edges_recall_vehicle.parquet` | `(Recall)-[:AFFECTS]->(Vehicle)` | Explode `Recall.affected_vehicle_keys[]` | — |
| `edges_recall_component.parquet` | `(Recall)-[:TARGETS_COMPONENT]->(Component)` | Explode `Recall.component_ids[]` | — |
| `edges_inv_vehicle.parquet` | `(Investigation)-[:INVESTIGATES]->(Vehicle)` | Explode `Investigation.affected_vehicle_keys[]` | — |
| `edges_inv_component.parquet` | `(Investigation)-[:FOCUSES_ON]->(Component)` | Explode `Investigation.component_ids[]` | — |
| `edges_inv_recall.parquet` | `(Investigation)-[:LED_TO]->(Recall)` | Join on **normalized** `campaign_id` (`YY[VECT]-NNN` / 9-char padded) — verified **100% PoC join rate** | — |
| `edges_tsb_vehicle.parquet` | `(TSB)-[:APPLIES_TO]->(Vehicle)` | Explode `TSB.affected_vehicle_keys[]` | — |
| `edges_tsb_component.parquet` | `(TSB)-[:ADDRESSES_COMPONENT]->(Component)` | Explode `TSB.component_ids[]` | — |
| `edges_dtc_component.parquet` | `(DTC)-[:MAPS_TO_COMPONENT]->(Component)` | Deterministic SAE J2012 subsystem taxonomy + OBDex `affected_components[]` keyword mapping | `mapping_method`, `confidence` |
| `edges_vehicle_powertrain.parquet` | `(Vehicle)-[:SHARES_POWERTRAIN_WITH]->(Vehicle)` | **Guarded self-join** on EPA specs (undirected, stored once `vehicle_a < vehicle_b`):<br>• **ICE/Hybrid:** `(make, cylinders, displ, fuelType1, drive)` where `cylinders IS NOT NULL AND displ IS NOT NULL` and `abs(year_a - year_b) <= 2` and `model_a != model_b` (~3,930 edges)<br>• **EV (optional):** `(make, fuelType1='Electricity', evMotor, drive)` where `evMotor IS NOT NULL` (avoids 249 false cross-platform EV edges) | `shared_signature`, `powertrain_kind` (`ice_hybrid` \| `ev`) |

**Estimated Total:** ~130k–260k relationships (~33–65% of Neo4j Aura Free's 400k limit).

### 5.5 Idempotent Bulk Ingestion Pattern
1. **Constraints & Indexes First:** Create uniqueness constraints on `mfr_id`, `vehicle_key`, `component_id`, `campaign_id`, `action_number`, `nhtsa_id`, and `code`, plus lookup indexes on `Vehicle(make, model, year)`, `Component(l1_category)`, and `Recall(do_not_drive, park_outside)`.
2. **Batched `UNWIND` + `MERGE`:** Load nodes first, then edges in transaction batches of `2,000–5,000` rows.

---

## 6. Runtime vs. Offline Role of vPIC VIN Decoder API

- **Online Runtime Tool (Primary — Layer 3 LangGraph):** When a user submits a 17-char VIN, call `GET https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{VIN}?format=json`, parse comma-separated `ErrorCode` (reject only fatal codes like `7`/`400`), coerce `""` → `null`, and route `(Make, Model, Series, ModelYear)` through the **exact same §3.3 canonicalizer** to resolve `vehicle_key` for Neo4j + Qdrant queries.
- **Optional Offline Batch Enrichment:** `POST https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/` (50 VINs/request) works on NHTSA's 11-char VIN prefixes (`ErrorCode: "6"`), enabling optional offline plant/trim lookup if needed later.

---

## 7. Automated Data Quality Gates (Pre-Indexing)

Before Gold artifacts are approved for indexing into Qdrant Cloud and Neo4j Aura, the pipeline runs 4 automated assertions:

1. **Zero PII Leakage Gate:** Independent regex audit over `qdrant_points.parquet` (`text`, `text_dense`, `text_sparse`) must report **0** raw emails, phone numbers, or 17-char VINs.
2. **Cross-Store Referential Integrity Gate:**
   - 100% of graph edge endpoints exist in corresponding `nodes_*.parquet` tables.
   - 100% of `vehicle_keys`, `component_ids`, and `campaign_ids` in `qdrant_points.parquet` exist in the Graph node tables.
   - `INV → RCL` normalized join rate verified ≥ 98% for post-2010 in-scope recalls.
3. **Free-Tier Budget Gate:**
   - Fail build if Neo4j nodes > `160,000` or edges > `350,000`.
   - Fail build if estimated Qdrant RAM footprint > `750 MB`.
4. **Coverage & Sanity Report:** Emit `data/gold/build_report.md` summarizing row counts per OEM/year, TSB & ODINO deduplication ratios, top 10 recalls (with `do_not_drive`/`park_outside` flags), DTC-to-Component mapping coverage %, EPA join match rate %, and PII redaction counts.

---

## 8. Open Design Decisions (To Lock Down Before Implementation)

| # | Decision | Recommended Default | Alternatives |
|---|---|---|---|
| 1 | **Dense Embedding Model** | API model (`text-embedding-004` / `text-embedding-3-small`) or local FastEmbed (`BAAI/bge-base-en-v1.5`, 768-dim) — must match query-time runtime | Local FastEmbed if backend is Python; API embedding if backend is serverless/Vercel |
| 2 | **Complaint Volume Window** | All 2020–2026 crash/fire/injury complaints + all `LDATE >= 20240101` complaints (~75k–110k Qdrant points; full 2020–2026 in Graph rollups) | Tighter OEM set (4–5 OEMs) to include older non-severe complaints |
| 3 | **OBD-II DTC License** | `OBDex generic.min.json` (9,533 rich codes; verify repo license before commercial use) | MIT-licensed `mytrile` CSV (3,071 codes, narrower generic coverage) |
| 4 | **Gold Artifact Hosting** | Local disk + optional Hugging Face Datasets / GitHub Releases snapshot for reproducibility | Cloud object storage (S3 / GCS / Cloudflare R2) |
