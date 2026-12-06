# OBD-II DTC Dataset Skeleton & Schema Specification

> **Source Folder:** `dataset/rawdata/dtc/`  
> **Pipeline Stage:** Bronze → Silver → Gold (Qdrant Hybrid Search & Neo4j Knowledge Graph)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)

---

## 1. Files in `dataset/rawdata/dtc/`

| File | Role | Format | Ingested? | Key Notes |
|---|---|---|---|---|
| `obdex_generic.min.json` | **Primary OBD-II DTC Dataset** (OBDex) | JSON array, **9,533 unique codes** (31.7 MB raw bilingual `{de, en}` → ~17.2 MB `.en`-only JSON; ~4 MB compressed Parquet) | **Yes (Core)** | Covers all SAE J2012 generic prefixes: `P0` (3,705), `P2` (3,495), `U0` (1,055), `C0` (626), `B0` (323), `U3` (174), `P3` (155). Rich structured fields: localized `title.en`, `description.en`, `affected_components[]`, `common_causes[]`, `symptoms[]`, `repair`, `flags`, `related_codes[]` (46,824 refs, 100% internal integrity), `references[]`, `sources[]`, `reviewed`. |
| `mytrile_obd_trouble_codes.csv` | **MIT-Licensed Fallback Dataset** (`mytrile/obd-trouble-codes`) | Headerless CSV, **2 cols** (`code`, `description`), **3,071 unique rows** (168 KB) | **Fallback Only** | Retained strictly as an MIT-licensed fallback (see `dataingestplan.md` §8 Decision #3). **Why not primary:** omits *all* `P2`, `P3`, `C0`, `B0`, `U0`, and `U3` SAE J2012 generic codes (only 483 `P0` codes overlap with OBDex; remaining 2,588 rows are terse 1-line legacy OEM-specific `B1`/`P1`/`C1`/`B2`/`U1`/`U2`/`C2` codes with no symptoms, causes, components, or repair metadata). Upstream `.json` is corrupted, so only the CSV is archived. |
| `manifest.json` | **Download Provenance** | JSON (810 bytes) | **Metadata Only** | Stores `source_url`, `filename`, `downloaded_at`, `sha256`, `byte_size`, `record_count`, and `verified` flag for both Bronze files. |

---

## 2. Database Schema Diagram (Tables, Primary Keys & Relationships)

### 2.1 Bronze / Staging Source Tables

```mermaid
erDiagram
    OBDEX_GENERIC_JSON {
        varchar code PK "5-char SAE J2012 generic code (e.g. P0301)"
        varchar category "powertrain | network | chassis | body"
        json title "Localized object {en, de} (100% populated)"
        json description "Localized object {en, de} (100% populated)"
        varchar_array affected_components "Snake-case component tokens (9,532/9,533)"
        json_array common_causes "Array of {id, likelihood, label:{en, de}}"
        json_array symptoms "Array of localized {en, de} strings"
        json repair "{difficulty, diy_possible, estimated_cost_eur[], estimated_hours[]}"
        json flags "{mil, emissions_relevant, drive_cycle_required, limp_mode_possible}"
        varchar_array related_codes "Related DTC codes (46,824 refs, 100% in-table)"
        varchar_array references "Standards references (e.g. sae:J2012)"
        varchar_array sources "Citation URLs"
        date reviewed "Last editorial review date (YYYY-MM-DD)"
    }

    MYTRILE_DTC_CSV {
        varchar code PK "Col 1: 5-char OBD-II code (e.g. P0100, P1100)"
        text description "Col 2: Single-line terse English description"
    }

    OBDEX_GENERIC_JSON |o--o| MYTRILE_DTC_CSV : "MIT fallback overlap on code (483 P0 codes)"
```

### 2.2 Silver / Gold Canonical Tables (Graph + Vector Store)

```mermaid
erDiagram
    NODES_DTC {
        varchar code PK "Canonical 5-char uppercase DTC (e.g. P0301)"
        varchar title "Extracted from title.en"
        text description "Extracted from description.en"
        varchar system "Derived char 1: Powertrain | Chassis | Body | Network"
        varchar scope "Derived char 2: Generic (0/2/3) | OEM-Specific (1)"
        varchar subsystem "Derived char 3 (SAE J2012, e.g. Ignition-Misfire)"
        varchar_array affected_components "OBDex affected_components[] tokens"
        varchar_array symptoms "Extracted symptoms[].en"
        varchar_array common_causes "Extracted common_causes[].label.en"
        varchar_array related_codes "Self-referencing DTC codes[]"
        varchar repair_difficulty "easy | medium | hard | shop_only"
        boolean diy_possible "From repair.diy_possible"
        boolean mil_flag "From flags.mil"
        boolean emissions_relevant "From flags.emissions_relevant"
        boolean limp_mode_possible "From flags.limp_mode_possible"
    }

    NODES_COMPONENT {
        varchar component_id PK "L1 or L1__L2 (shared canonical component key)"
        varchar name_canonical "Normalized NHTSA Component Name"
        varchar l1_category "Top-level System (e.g. ENGINE, ELECTRICAL SYSTEM)"
        varchar l2_subcategory "Nullable Sub-system"
    }

    EDGES_DTC_COMPONENT {
        varchar code PK,FK "-> NODES_DTC.code"
        varchar component_id PK,FK "-> NODES_COMPONENT.component_id"
        varchar mapping_method "sae_j2012_taxonomy | keyword_affected_components | hybrid"
        float confidence "Mapping confidence score (0.0 - 1.0)"
    }

    QDRANT_DTC_POINTS {
        uuid point_id PK "uuid5(DNS, dtc:{code}:0)"
        varchar source_id FK "-> NODES_DTC.code (also stored in parent_id)"
        varchar doc_type "Constant: dtc"
        varchar source_authority "Constant: diagnostic_ref"
        varchar_array dtc_codes "Indexed keyword[] ([code, ...related_codes])"
        varchar_array component_l1s "Indexed keyword[] (mapped L1 categories)"
        varchar_array component_ids "Indexed keyword[] (mapped component_ids)"
        text text_dense "Contextual header + natural language diagnostic card"
        text text_sparse "Header + code + related_codes[] for BM25"
        text text "Grounded passage for LLM & UI citation drawer"
    }

    QDRANT_COMPLAINT_POINTS {
        uuid point_id PK "uuid5(DNS, complaint:{odino}:0)"
        varchar source_id "ODINO"
        varchar_array dtc_codes FK "Regex-extracted DTCs from CDESCR (7.3k+ hits)"
    }

    NODES_DTC ||--o{ EDGES_DTC_COMPONENT : "MAPS_TO_COMPONENT"
    NODES_COMPONENT ||--o{ EDGES_DTC_COMPONENT : "MAPPED_FROM_DTC"
    NODES_DTC ||--o{ NODES_DTC : "related_codes[] (100% in-table)"
    NODES_DTC ||--|| QDRANT_DTC_POINTS : "1 atomic card per code"
    QDRANT_COMPLAINT_POINTS }o--o{ NODES_DTC : "CDESCR extracted dtc_codes[]"
```

---

## 3. Joins Applied Between Tables

| # | Left Table | Right Table | Join Type | Join Condition / Key Normalization | Purpose |
|---|---|---|---|---|---|
| **J1** | `OBDEX_GENERIC_JSON` *(Primary)* | `MYTRILE_DTC_CSV` *(Fallback)* | `COALESCE` / Source Switch | `UPPER(TRIM(o.code)) = UPPER(TRIM(m.code))` | Primary ingestion reads `OBDEX_GENERIC_JSON` (9,533 codes). `MYTRILE_DTC_CSV` is only substituted if a strict MIT-only license profile is enabled (483 overlapping `P0` codes). |
| **J2** | `NODES_DTC` | `NODES_COMPONENT` *(via `EDGES_DTC_COMPONENT`)* | `INNER JOIN` *(rule + keyword bridge)* | Deterministic SAE J2012 `subsystem` taxonomy rule **+** keyword matching over `affected_components[]` → `c.component_id` | Builds `(DTC)-[:MAPS_TO_COMPONENT]->(Component)` graph edges with provenance attributes `mapping_method` and `confidence`, bridging OBD-II fault codes to NHTSA Recalls, TSBs, Investigations, and Complaint rollups. |
| **J3** | `NODES_DTC` | `NODES_DTC` *(Self-Reference)* | Logical Self-Join (`UNNEST(related_codes)`) | `UPPER(TRIM(related_code)) = target.code` | Links co-occurring or diagnostically adjacent fault codes (e.g. `P0301` → `P0300`, `P0351`, `P0201`). **100.0% (46,824 / 46,824)** of `related_codes[]` resolve within `NODES_DTC`. Appended to `text_sparse` and `dtc_codes[]` for BM25/payload expansion. |
| **J4** | `COMPLAINTS` / `QDRANT_COMPLAINT_POINTS` | `NODES_DTC` | Logical Cross-Dataset Join (`UNNEST(dtc_codes)`) | `UPPER(regex_extract(CDESCR, '\b[PCBU][0-3][0-9A-F]{3}\b')) = d.code` | Connects owner-reported fault codes found inside NHTSA complaint narratives (`7.3k+` extracted hits) to canonical `:DTC` diagnostic definitions and mapped components. |
| **J5** | `QDRANT_DTC_POINTS` | `NODES_DTC` | Logical FK (`source_id` / `parent_id`) | `q.source_id = d.code` | Guarantees 1-to-1 referential integrity between Qdrant diagnostic cards (`doc_type = 'dtc'`) and Neo4j `:DTC` nodes (verified in `dataingestplan.md` §7 Cross-Store Referential Integrity Gate). |

---

## 4. What Information Is Extracted (Field-to-Purpose Mapping)

1. **Identity & `.en` Localization Extraction (`obdex_generic.min.json`)**
   - `code` → canonical uppercase 5-char primary key (`P0301`). 9,533 unique codes, 0 duplicates.
   - All bilingual `{de, en}` fields are stripped to English `.en` only during Silver normalization (reducing raw JSON payload from 31.7 MB to ~17.2 MB uncompressed / ~4 MB Parquet; 0 missing `.en` titles or descriptions):
     - `title.en` → `NODES_DTC.title`
     - `description.en` → `NODES_DTC.description`
     - `symptoms[].en` → `NODES_DTC.symptoms[]`
     - `common_causes[].label.en` (with `likelihood`: `high` / `medium` / `low`) → `NODES_DTC.common_causes[]` & Qdrant card body

2. **Deterministic SAE J2012 Taxonomy Derivation (from `code` Characters 1–3)**
   - Neither OBDex nor Mytrile provides a full SAE J2012 subsystem hierarchy directly, so Silver derives `system`, `scope`, and `subsystem` deterministically from the 5-character code prefix:
     - **Char 1 → `system`:** `P` = `Powertrain` (7,355), `U` = `Network` (1,229), `C` = `Chassis` (626), `B` = `Body` (323).
     - **Char 2 → `scope`:** `0`, `2`, `3` = `Generic` (all 9,533 OBDex codes); `1` = `OEM-Specific` (present only in Mytrile fallback or complaint-extracted OEM codes).
     - **Char 3 (for `P0`/`P2` Powertrain Generic) → `subsystem`:**
       - `0` → `Fuel & Air Metering / Auxiliary Emission Controls`
       - `1` / `2` → `Fuel & Air Metering`
       - `3` → `Ignition System / Misfire`
       - `4` → `Auxiliary Emission Controls`
       - `5` → `Vehicle Speed Control & Idle Control System`
       - `6` → `Computer Output Circuit`
       - `7` / `8` / `9` → `Transmission`
       - `A` / `B` / `C` → `Hybrid / EV Propulsion`
     - *Example:* `P0301` → `system: "Powertrain"`, `scope: "Generic"`, `subsystem: "Ignition System / Misfire"`.

3. **Component Mapping & Graph Edge Signals (`EDGES_DTC_COMPONENT`)**
   - `affected_components[]` (9,532/9,533 populated; snake_case tokens such as `ignition_coil_cylinder_1`, `spark_plug_cylinder_1`, `fuel_injector_cylinder_1`) combined with the derived SAE J2012 `subsystem` are mapped to canonical NHTSA `NODES_COMPONENT.component_id` values.
   - Each edge records `mapping_method` (`sae_j2012_taxonomy`, `keyword_affected_components`, or `hybrid`) and `confidence` (`0.0–1.0`) so downstream graph traversals can filter or weight DTC-to-Component hops.

4. **Diagnostic Severity, Repair & Provenance Metadata**
   - `flags` (`mil`, `emissions_relevant`, `drive_cycle_required`, `limp_mode_possible`) → consumer severity and drivability context.
   - `repair` (`difficulty`: `easy` [750] / `medium` [5,072] / `hard` [1,876] / `shop_only` [1,834], `diy_possible`, `estimated_cost_eur`, `estimated_hours`) → diagnostic triage context.
   - `related_codes[]` (9,531/9,533 populated; 46,824 total references) → exact-token BM25 expansion and related-code lookup.
   - `references[]` (e.g. `sae:J2012`), `sources[]`, and `reviewed` → provenance metadata retained in Silver/Gold.

5. **Atomic Qdrant Diagnostic Cards (`QDRANT_DTC_POINTS`)**
   - **Chunking Rule:** Strictly **1 atomic card per DTC code** (9,533 points total), tagged `doc_type = "dtc"` and `source_authority = "diagnostic_ref"`.
   - **Deterministic Point ID:** `uuid5(NAMESPACE_DNS, f"dtc:{code}:0")` for 100% idempotent upserts.
   - **Contextual Header:** `[DTC {code} | {system} / {subsystem} | Mapped Component: {component_l1s}]`
   - **Dual-Vector Construction:**
     - `text_dense`: Contextual header + `title.en` + `description.en` + `affected_components[]` + `symptoms[].en` + `common_causes[].label.en`.
     - `text_sparse` (BM25): Contextual header + exact `code` + `related_codes[]` + `affected_components[]` tokens for exact fault-code matching.
   - **Indexed Payload Fields:** `doc_type`, `source_authority`, `dtc_codes[]`, `component_l1s[]`, `component_ids[]`, plus `source_id` / `parent_id` (`code`) for cross-store citation linking.
