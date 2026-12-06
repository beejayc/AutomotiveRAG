# EPA Vehicle Specs Dataset Skeleton & Schema Specification

> **Source Folder:** `dataset/rawdata/epa/`  
> **Pipeline Stage:** Bronze → Silver → Gold (Neo4j Knowledge Graph Vehicle Spine & Cross-Store `vehicle_key` Alignment)  
> **Reference Plan:** [dataingestplan.md](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/dataingestplan.md)

---

## 1. Files in `dataset/rawdata/epa/`

| File | Role | Format | Ingested? | Key Notes |
|---|---|---|---|---|
| `vehicles.csv.zip` *(contains `vehicles.csv`)* | **Primary Vehicle Specs & Powertrain Dataset** (EPA / FuelEconomy.gov) | Headered CSV (UTF-8), **84 cols**, **50,744 rows** (MY 1984–2027; 2,233,015 bytes) | **Yes (Core — Graph Enrichment)** | One row per EPA vehicle configuration/trim (`id` PK, strictly unique). Filtered to PoC scope (8 target OEMs, MY `2018–2026`: 3,684 rows). Enriches `:Vehicle` nodes and generates guarded `SHARES_POWERTRAIN_WITH` edges. **Not** chunked into Qdrant; aligns via shared `vehicle_key`. |
| `manifest.json` | **Download Provenance** | JSON (320 bytes) | **Metadata Only** | Stores `source_url` (`https://fueleconomy.gov/feg/epadata/vehicles.csv.zip`), `filename`, `downloaded_at` (`2026-12-04T21:06:54Z`), `sha256`, `byte_size`, `verified`, `row_count` (`50744`), and `column_count` (`84`). |

---

## 2. Database Schema Diagram (Tables, Primary Keys & Relationships)

### 2.1 Bronze / Staging Source Table (84 Columns — Core Extracted Subset Shown)

```mermaid
erDiagram
    EPA_VEHICLES_CSV {
        int id PK "Unique EPA configuration ID (50,744 unique rows)"
        varchar make "OEM name in Title Case (e.g. Ford, Chevrolet, Tesla)"
        varchar model "Raw trim/tire/charger model string (e.g. Blazer EV FWD 22 inch tire)"
        varchar baseModel "Canonical base model without trim suffixes (e.g. Blazer, F150, Model 3)"
        int year "Model Year (1984-2027; PoC filter: 2018-2026)"
        varchar atvType "Alt-fuel type: blank(ICE), Hybrid, Plug-in Hybrid, EV, FFV, Diesel, FCV, eFCV"
        float cylinders "Engine cylinder count (blank/NULL for EV, FCV, eFCV)"
        float displ "Engine displacement in liters (blank/NULL for EV, FCV, eFCV)"
        varchar evMotor "Electric motor spec (e.g. 191 kW ACPM, 98 and 195 kW AC 3-Phase)"
        varchar drive "Drivetrain (FWD, AWD, RWD, 4WD, Part-time 4WD)"
        varchar fuelType1 "Primary fuel (Regular/Premium Gasoline, Electricity, Diesel, Hydrogen; blank on eFCV)"
        varchar fuelType "Combined fuel label (e.g. Electricity and Hydrogen on eFCV)"
        varchar fuelType2 "Secondary fuel for PHEV / FFV / Bifuel"
        varchar trany "Transmission description (e.g. Automatic (S10), Automatic (A1))"
        varchar VClass "EPA Vehicle Size Class (e.g. Midsize Cars, Standard Pickup Trucks 4WD)"
        int comb08 "Combined MPG / MPGe for primary fuel"
        int city08 "City MPG / MPGe for primary fuel"
        int highway08 "Highway MPG / MPGe for primary fuel"
        int range "EPA electric range in miles (0 for non-EV)"
        varchar tCharger "Turbocharger flag (T or blank)"
        varchar sCharger "Supercharger flag (S or blank)"
        varchar mfrCode "3-char EPA manufacturer code"
    }
```

> **Note:** The raw CSV contains **84 columns** total; the remaining 62 columns are granular fuel-cost, CO2/GHG tailpipe, unrounded EPA test cycle (`city08U`, `highway08U`, `comb08U`, `UCity`, `UHighway`), PHEV utility-factor (`cityUF`, `combinedUF`, `phevCity`, `phevHwy`, `phevComb`), luggage/passenger volume (`hlv`, `hpv`, `lv2`, `lv4`, `pv2`, `pv4`), charging descriptor (`charge120`, `charge240`, `c240Dscr`), and audit timestamp (`createdOn`, `modifiedOn`) fields retained in Bronze only.

### 2.2 Silver / Gold Canonical Tables (Knowledge Graph Vehicle Spine & Powertrain Self-Join)

```mermaid
erDiagram
    NODES_MANUFACTURER {
        varchar mfr_id PK "Canonical OEM ID (e.g. FORD, CHEVROLET, TOYOTA)"
        varchar name_canonical "Canonical uppercase OEM name"
        varchar_array raw_aliases "Aggregated raw OEM strings across all 7 sources"
    }

    NODES_VEHICLE {
        varchar vehicle_key PK "MAKE|MODEL|YEAR (e.g. FORD|F-150|2022, CHEVROLET|BLAZER EV|2024)"
        varchar make FK "Canonical OEM -> NODES_MANUFACTURER.mfr_id"
        varchar model "Canonical Model (via baseModel + EV guard + vPIC Series merge)"
        int year "Model Year (2018-2026)"
        varchar_array vclasses "Aggregated distinct EPA VClass[]"
        varchar_array fuel_types "Aggregated distinct EPA fuelType1[] (fallback fuelType)"
        varchar_array drive_types "Aggregated distinct EPA drive[]"
        varchar_array powertrain_signatures "Aggregated distinct ICE/Hybrid & EV powertrain signatures[]"
        int mpg_comb_min "MIN(comb08) across all trims for this vehicle_key"
        int mpg_comb_max "MAX(comb08) across all trims for this vehicle_key"
        boolean is_ev_available "TRUE if any linked EPA row has atvType = 'EV' or fuelType1 = 'Electricity'"
    }

    EDGES_MFR_VEHICLE {
        varchar mfr_id PK,FK "-> NODES_MANUFACTURER.mfr_id"
        varchar vehicle_key PK,FK "-> NODES_VEHICLE.vehicle_key"
    }

    EDGES_VEHICLE_POWERTRAIN {
        varchar vehicle_a PK,FK "-> NODES_VEHICLE.vehicle_key (stored once: vehicle_a < vehicle_b)"
        varchar vehicle_b PK,FK "-> NODES_VEHICLE.vehicle_key (model_a != model_b, abs(year_a - year_b) <= 2)"
        varchar shared_signature PK "Matched powertrain signature key"
        varchar powertrain_kind "Enum: ice_hybrid | ev"
    }

    VPIC_RUNTIME_DECODE {
        varchar vin PK "17-char user VIN (or 11-char NHTSA VIN prefix)"
        varchar Make "Title Case OEM from vPIC REST API"
        varchar Model "Title Case Model (may omit Series, e.g. Silverado)"
        varchar Series "Sub-model / series (e.g. 1500) merged with Model"
        int ModelYear "Decoded Model Year"
        varchar resolved_vehicle_key FK "Canonical MAKE|MODEL|YEAR -> NODES_VEHICLE.vehicle_key"
    }

    NODES_MANUFACTURER ||--o{ EDGES_MFR_VEHICLE : "PRODUCES"
    NODES_VEHICLE ||--|| EDGES_MFR_VEHICLE : "PRODUCED_BY"
    NODES_VEHICLE ||--o{ EDGES_VEHICLE_POWERTRAIN : "SHARES_POWERTRAIN_WITH (vehicle_a)"
    NODES_VEHICLE ||--o{ EDGES_VEHICLE_POWERTRAIN : "SHARES_POWERTRAIN_WITH (vehicle_b)"
    VPIC_RUNTIME_DECODE }o--|| NODES_VEHICLE : "CANONICALIZES_TO (vehicle_key)"
```

---

## 3. Joins Applied Between Tables

| # | Left Table | Right Table | Join Type | Join Condition / Key Normalization | Purpose |
|---|---|---|---|---|---|
| **J1** | `EPA_VEHICLES_CSV` *(filtered to 8 target OEMs, `year` in `2018–2026`)* | `NODES_VEHICLE` | `GROUP BY` / `LEFT JOIN` *(multi-powertrain aggregation)* | `canonical_make(e.make) = v.make` AND `canonical_model(e.baseModel, e.atvType) = v.model` AND `e.year = v.year`<br>**Key Rules:**<br>1. Use `baseModel` (not raw `model`, which has trim/tire/charger suffixes like `Blazer EV FWD 22 inch tire`).<br>2. **EV-Variant Guard:** When `e.atvType == 'EV'` on shared ICE/EV `baseModel`s (`BLAZER`, `EQUINOX`, `SILVERADO`), append `" EV"` so `BLAZER EV`, `EQUINOX EV`, and `SILVERADO EV` do not collide with their ICE counterparts.<br>3. Aggregate multi-valued arrays (`vclasses[]`, `fuel_types[]`, `drive_types[]`, `powertrain_signatures[]`) + `MIN/MAX(comb08)` because **70.4%** of `(make, baseModel, year)` vehicles in audit (72.5% in 2018–2026 PoC snapshot) have **>1 powertrain**. | Enriches canonical `:Vehicle` nodes with EPA size class, fuel, drivetrain, powertrain signatures, combined MPG/MPGe range, and `is_ev_available` without duplicating `:Vehicle` nodes. |
| **J2** | `NODES_MANUFACTURER` | `NODES_VEHICLE` *(via `EDGES_MFR_VEHICLE`)* | `INNER JOIN` | `e.mfr_id = m.mfr_id` AND `e.vehicle_key = v.vehicle_key` (where `m.mfr_id = canonical_make(v.make)`) | Builds `(Manufacturer)-[:PRODUCES]->(Vehicle)` graph edges linking the 8 canonical OEMs to all ~800–1,200 `:Vehicle` nodes. |
| **J3a** | `EPA_VEHICLES_CSV` *(alias `a`, resolved to `vehicle_a`)* | `EPA_VEHICLES_CSV` *(alias `b`, resolved to `vehicle_b`)* → `EDGES_VEHICLE_POWERTRAIN` | **Guarded Self-Join** *(ICE / Hybrid)* | `a.make = b.make` AND `a.cylinders = b.cylinders` AND `a.displ = b.displ` AND `a.fuelType1 = b.fuelType1` AND `a.drive = b.drive`<br>**Mandatory Guards:**<br>• `a.cylinders IS NOT NULL AND a.displ IS NOT NULL` *(excludes 335+ EV/FCV/eFCV blank rows so they never false-join)*<br>• `a.model_canonical != b.model_canonical` *(cross-model only)*<br>• `ABS(a.year - b.year) <= 2`<br>• `vehicle_a < vehicle_b` *(undirected, stored once)* | Builds `(Vehicle)-[:SHARES_POWERTRAIN_WITH]->(Vehicle)` edges (`powertrain_kind = 'ice_hybrid'`, ~3,930 edges) so GraphRAG can surface cross-model recalls/TSBs/complaints on shared engines/drivetrains. |
| **J3b** | `EPA_VEHICLES_CSV` *(alias `a`, resolved to `vehicle_a`)* | `EPA_VEHICLES_CSV` *(alias `b`, resolved to `vehicle_b`)* → `EDGES_VEHICLE_POWERTRAIN` | **Guarded Self-Join** *(Optional EV)* | `a.make = b.make` AND `a.fuelType1 = 'Electricity'` AND `b.fuelType1 = 'Electricity'` AND `a.evMotor = b.evMotor` AND `a.drive = b.drive`<br>**Mandatory Guards:**<br>• `a.evMotor IS NOT NULL AND a.evMotor != ''` *(avoids 249 false cross-platform EV edges)*<br>• `a.model_canonical != b.model_canonical`<br>• `ABS(a.year - b.year) <= 2`<br>• `vehicle_a < vehicle_b` *(undirected, stored once)* | Optional EV powertrain sharing edges (`powertrain_kind = 'ev'`), strictly matching identical `evMotor` + `drive` within the same OEM. |
| **J4** | `VPIC_RUNTIME_DECODE` *(vPIC VIN API)* | `NODES_VEHICLE` *(and Qdrant `vehicle_keys[]`)* | Logical Runtime Lookup (`vehicle_key`) | `canonical_make(vpic.Make) \| canonical_model(merge(vpic.Model, vpic.Series)) \| vpic.ModelYear = v.vehicle_key` *(e.g. vPIC `Silverado` + `Series: "1500"` → `CHEVROLET\|SILVERADO 1500\|2022`; EPA `F150` → `FORD\|F-150\|2022`)* | Guarantees 1-to-1 runtime VIN-to-Graph and VIN-to-Qdrant alignment through the shared §3.3 canonicalizer. |

---

## 4. What Information Is Extracted (Field-to-Purpose Mapping)

1. **Identity & Canonical Model Resolution Keys**
   - `id` → Bronze primary key (50,744 unique configuration rows; provenance only).
   - `make` → Uppercase + OEM alias map (`Ford` → `FORD`, `Chevrolet` → `CHEVROLET`) matching `NODES_MANUFACTURER.mfr_id`.
   - `baseModel` (preferred over raw `model`) → Eliminates 2,056+ trim/tire/charger suffixes (e.g., `F150 Pickup 2WD` → `F150` → `F-150`; `Equinox EV AWD (19 kW Charger)` → `Equinox`).
   - `atvType` → **EV-Variant Guard** (`atvType == 'EV'` splits `BLAZER EV`, `EQUINOX EV`, `SILVERADO EV` from ICE `BLAZER`, `EQUINOX`, `SILVERADO`) and sets `is_ev_available`.
   - `year` → Model year filtered to `2018–2026` (raw file spans `1984–2027`).
2. **Powertrain Signature & Self-Join Attributes**
   - `cylinders`, `displ` → ICE/Hybrid engine signature components; **strictly guarded `IS NOT NULL`** because EV (`atvType = 'EV'`), FCV (`atvType = 'FCV'`), and eFCV (`atvType = 'eFCV'`, e.g., 2025–2026 Honda `CR-V e-FCEV`) leave both blank (335 audit rows / 418 rows in 2018–2026 PoC scope).
   - `evMotor` → Electric motor specification (`191 kW ACPM`, `98 and 195 kW AC 3-Phase`); required non-null guard for optional EV `SHARES_POWERTRAIN_WITH` edges.
   - `fuelType1` (with fallback to `fuelType` when blank, as on `eFCV` rows where `fuelType1 == ''` and `fuelType == 'Electricity and Hydrogen'`) → Primary fuel type aggregated into `fuel_types[]` and used in powertrain signatures.
   - `drive` → Drivetrain (`Front-Wheel Drive`, `All-Wheel Drive`, `Rear-Wheel Drive`, `4-Wheel Drive`, `Part-time 4-Wheel Drive`) aggregated into `drive_types[]` and used in powertrain signatures.
3. **Vehicle Classification & Efficiency Rollups (`NODES_VEHICLE`)**
   - `VClass` → Aggregated into `vclasses[]` (e.g., `Midsize Cars`, `Standard Pickup Trucks 4WD`).
   - `comb08` → Aggregated across trims into `mpg_comb_min` and `mpg_comb_max` (combined MPG for ICE/Hybrid, MPGe for EV).
4. **Cross-Store Role (No Standalone Qdrant Points)**
   - EPA specs are **not** embedded as standalone documents in Qdrant `automotive_safety_v1`. Instead, they enrich `:Vehicle` nodes and `SHARES_POWERTRAIN_WITH` edges in Neo4j/Memgraph, while the shared canonical `vehicle_key` (`"{MAKE}|{MODEL}|{YEAR}"`) connects Graph traversals, Qdrant `vehicle_keys[]` array payload filters, and live vPIC VIN decoding.
