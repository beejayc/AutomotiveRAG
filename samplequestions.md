# AutoSafety Intelligence — Sample Questions Guide

This guide provides **20 curated sample questions** across four retrieval modes supported by **AutoSafety Intelligence** (2018–2026 U.S. vehicles across Ford, Toyota, Honda, Chevrolet, Tesla, Hyundai, Kia, and Subaru + universal SAE J2012 OBD-II DTCs):

1. **Semantic Search (Dense Vector — Qdrant `BAAI/bge-base-en-v1.5`)** — Natural-language symptom descriptions where the user does not know exact campaign IDs or technical component names.
2. **Keyword Search (Sparse Lexical — Qdrant `Qdrant/bm25`)** — Exact recall campaign IDs, ODI investigation numbers, OBD-II DTC codes, and technical terms.
3. **Graph-Only Multi-Hop (Neo4j AuraDB Knowledge Graph)** — Multi-hop traversals (`SHARES_POWERTRAIN_WITH`, `LED_TO`, `MAPS_TO_COMPONENT`, `HAS_DEFECT_STATS`, `TARGETS_COMPONENT`, `AFFECTS`) and dataset-wide aggregations that vector search alone cannot solve.
4. **Graph + Hybrid Combined (Parallel Neo4j + Qdrant RRF + Smart Merge)** — Complex questions requiring *both* multi-hop graph structure/counts and rich narrative text (remedies, symptoms, TSB procedures, and owner reports).

---

## 1. Semantic Search Questions (Dense Embeddings)

*Best solved by dense semantic similarity when users describe real-world driving symptoms in plain English without exact NHTSA IDs or jargon.*

1. **Sticky Steering Feel on Highway**
   > *"My 2022 Honda Civic steering wheel feels sticky and requires extra effort to make small lane corrections on the highway. Is this a known safety defect?"*
   - **Why Semantic Search:** Matches owner descriptions of "sticky / momentary increase in steering effort" to NHTSA steering worm-gear defect investigations and recalls without needing exact part terminology.

2. **Sudden Loss of Power While Merging**
   > *"Are there known safety issues causing sudden loss of acceleration or engine stalling while merging onto the highway in a 2021 Ford Bronco?"*
   - **Why Semantic Search:** Bridges everyday phrasing ("sudden loss of acceleration / stalling") to technical valve-train and engine failure narratives in recalls and ODI investigations.

3. **Burning Smell & Under-Hood Fire Risk While Parked**
   > *"I noticed a burning fluid smell coming from under the hood of my 2022 Hyundai Santa Fe after parking. Are there any fire-related safety advisories I should know about?"*
   - **Why Semantic Search:** Connects symptom-based fire concerns to brake-fluid / ABS module thermal-event recalls and triggers deterministic `PARK_OUTSIDE` safety banners when applicable.

4. **Harsh Shifting & Transmission Hesitation**
   > *"Owners of 2018 Ford F-150 trucks report harsh downshifts, shuddering, and slipping between gears—what do dealer bulletins and owner reports say?"*
   - **Why Semantic Search:** Maps colloquial drivetrain symptoms ("shuddering", "slipping", "harsh downshifts") to 10-speed automatic transmission TSBs and owner complaint clusters.

5. **Phantom Braking / Unexpected Deceleration**
   > *"Why does my 2022 Tesla Model 3 sometimes brake unexpectedly on open highways when nothing is in front of it, and has NHTSA investigated this?"*
   - **Why Semantic Search:** Links colloquial "phantom braking" to official ODI forward-collision-avoidance and Automatic Emergency Braking (AEB) investigation records.

---

## 2. Keyword Search Questions (Sparse BM25 + Exact IDs)

*Best solved by exact lexical matching and structured payload filters on campaign numbers, investigation IDs, DTC codes, and exact technical terms.*

1. **Exact NHTSA Recall Campaign ID**
   > *"What is the official safety defect, risk, and dealer remedy for NHTSA recall campaign 24V-635?"*
   - **Why Keyword Search:** Exact campaign token `24V-635` pins the exact recall record via BM25 + metadata filter with zero semantic drift.

2. **Exact ODI Investigation Action Number**
   > *"Summarize NHTSA ODI investigation EA22002—what defect was investigated and what was the outcome?"*
   - **Why Keyword Search:** Action number `EA22002` requires exact alphanumeric matching against `source_id` and investigation text.

3. **Exact OBD-II Diagnostic Trouble Code (Powertrain)**
   > *"What does OBD-II check-engine code P0301 mean, what are the common causes, and is it safe to keep driving?"*
   - **Why Keyword Search:** Exact SAE J2012 code `P0301` retrieves the authoritative OBD-II diagnostic reference without confusing it with adjacent codes (`P0300`, `P0302`).

4. **Exact Chassis / ABS DTC Code**
   > *"What does diagnostic trouble code C0035 indicate, and which braking system component does it relate to?"*
   - **Why Keyword Search:** Exact chassis code `C0035` matches the specific wheel-speed sensor / hydraulic brake diagnostic reference.

5. **Exact Recall Campaign + Specific Model Check**
   > *"Does recall 24V-744 apply to the 2023 Honda Civic Type R, and what component is replaced?"*
   - **Why Keyword Search:** Combines exact campaign ID `24V-744` with exact vehicle identity (`HONDA|CIVIC TYPE R|2023`) for high-precision lookup.

---

## 3. Graph-Only Multi-Hop Questions (Neo4j Knowledge Graph)

*Solved cleanly via multi-hop Cypher traversals and pre-aggregated graph edges in Neo4j AuraDB — questions that Qdrant Hybrid Search alone cannot answer accurately.*

1. **Shared Powertrain → Sibling-Model Recalls *(2–3 hops)***
   > *"Which sibling models share the same powertrain as the 2025 Chevrolet Blazer EV, and what safety recalls affect those sibling vehicles?"*
   - **Multi-Hop Path:** `Vehicle (2025 Blazer EV)` —`SHARES_POWERTRAIN_WITH`→ `Sibling Vehicle (2025 Equinox EV)` ←`AFFECTS`— `Recall`
   - **Why Hybrid Search Fails:** Vector search filters strictly to `Blazer EV` documents and does not know that the `2025 Equinox EV` shares the identical EV AWD powertrain, so it misses recalls filed under the sibling model.

2. **Investigation → Recall → Cross-Model Blast Radius *(3 hops)***
   > *"Which NHTSA ODI investigations on the 2021 Ford Bronco escalated into formal safety recalls, and what other models were affected by those recalls?"*
   - **Multi-Hop Path:** `Vehicle (2021 Ford Bronco)` ←`AFFECTS`— `Investigation (EA23002)` —`LED_TO`→ `Recall (24V-635)` —`AFFECTS`→ `Other Vehicles (e.g., 2021 Ford Edge, 2022 Bronco)`
   - **Why Hybrid Search Fails:** ODI investigations and NHTSA recalls are separate documents that rarely list each other's full affected-vehicle rosters; similarity search returns disconnected chunks instead of traversing the causal chain.

3. **OBD-II DTC → Component → Vehicle Recalls & TSBs *(3 hops)***
   > *"If my 2018 Ford Escape throws check-engine code P0300, which vehicle components does that code map to, and are there any safety recalls or TSBs targeting those components on my vehicle?"*
   - **Multi-Hop Path:** `DTC (P0300)` —`MAPS_TO_COMPONENT`→ `Component (ENGINE / FUEL_SYSTEM_GASOLINE / ELECTRICAL_SYSTEM)` ←`TARGETS_COMPONENT`— `Recall / TSB` —`AFFECTS`→ `Vehicle (2018 Ford Escape)`
   - **Why Hybrid Search Fails:** Official NHTSA recalls almost never print generic OBD-II codes like `P0300` verbatim — they name the *component* (`ENGINE`, `FUEL SYSTEM`). Lexical/vector search misses recalls without direct DTC overlap.

4. **Exact Complaint/Crash/Fire Aggregations + Official Recall Cross-Check *(2 hops + Aggregation)***
   > *"What are the most complained-about components on the 2022 Honda Civic (including complaint, crash, and fire counts), and which of those components have official safety recalls?"*
   - **Multi-Hop Path:** `Vehicle (2022 Honda Civic)` —`HAS_DEFECT_STATS`→ `Component (e.g., STEERING: 736 complaints, 27 crashes)` ←`TARGETS_COMPONENT`— `Recall / Investigation`
   - **Why Hybrid Search Fails:** Top-k vector search only retrieves ~8 individual complaint narratives — it cannot count all 736 complaints, sum 27 crashes, rank components globally, or join exact counts against official recalls on the same component.

5. **One-to-Many Investigation Escalation → Targeted Components *(3 hops)***
   > *"Which NHTSA investigations on the 2018–2020 Tesla Model 3 led to multiple safety recalls, and which components did those recalls target?"*
   - **Multi-Hop Path:** `Vehicle (2018–2020 Tesla Model 3)` ←`AFFECTS`— `Investigation (EA22002)` —`LED_TO`→ `Recalls (23V-085, 23V-838)` —`TARGETS_COMPONENT`→ `Component`
   - **Why Hybrid Search Fails:** Identifying investigations that spawned *multiple* separate recall campaigns and resolving their target components requires 1-to-many edge traversal (`LED_TO` + `TARGETS_COMPONENT`), which chunk-level retrieval cannot aggregate.

---

## 4. Graph + Hybrid Combined Questions (Parallel Neo4j + Qdrant Smart Merge)

*Best showcasing the full **Hybrid GraphRAG** architecture: LangGraph fans out to **Neo4j** (for multi-hop links, siblings, lineage, and exact stats) and **Qdrant Hybrid** (for detailed remedies, symptoms, and TSB narratives) in parallel, then merges overlapping records via Smart Merge.*

1. **Shared Powertrain Siblings + Detailed Recall Remedies**
   > *"Which models share the same 3.6L V6 AWD powertrain as the 2019 Chevrolet Blazer, do any of them have engine or electrical recalls, and what are the exact dealer remedies?"*
   - **Neo4j Graph contributes:** `2019 Blazer` —`SHARES_POWERTRAIN_WITH`→ `2018 Traverse` ←`AFFECTS`— `Recall` links.
   - **Qdrant Hybrid contributes:** Full recall defect descriptions, risk explanations, and dealer remedy text.

2. **Investigation Lineage + Root-Cause Narrative**
   > *"Did any NHTSA investigation on the 2018 Hyundai Sonata Hybrid lead to a formal safety recall, and what exact engine fire or stalling symptoms triggered it?"*
   - **Neo4j Graph contributes:** Verified `Vehicle (2018 Sonata Hybrid)` ←`AFFECTS`— `Investigation (EA19001)` —`LED_TO`→ `Recall (20V-024)` lineage.
   - **Qdrant Hybrid contributes:** Detailed ODI engineering analysis, failure mechanism, and owner-reported symptoms.

3. **Top Complaint Stats + Owner Symptom Narratives & TSB Context**
   > *"What are the top complained-about components on the 2018 Ford F-150 with exact crash and fire totals, and what specific powertrain symptoms and dealer TSBs are owners experiencing?"*
   - **Neo4j Graph contributes:** Exact `HAS_DEFECT_STATS` counts (e.g., `POWER_TRAIN`: 942 complaints, 7 crashes, 2 fires) and linked recalls/TSBs.
   - **Qdrant Hybrid contributes:** Representative owner complaint narratives and manufacturer TSB diagnostic summaries.

4. **DTC Code Bridge + Safety Driving Guidance & Related Recalls**
   > *"My 2018 Ford Escape has check-engine code P0300 and rough idling. Explain what P0300 means, which vehicle components it maps to, and whether any recalls or TSBs on my Escape cover those components."*
   - **Neo4j Graph contributes:** `DTC (P0300)` —`MAPS_TO_COMPONENT`→ `ENGINE / FUEL_SYSTEM_GASOLINE` ←`TARGETS_COMPONENT`— `Recall / TSB` —`AFFECTS`→ `2018 Ford Escape`.
   - **Qdrant Hybrid contributes:** Plain-language OBD-II definition, safe-driving guidance, and full text of matching recalls/TSBs.

5. **Multi-Model Recall Contagion + Urgent Advisory Check**
   > *"Check whether any NHTSA investigations on the 2022 Chevrolet Bolt EUV escalated into recalls affecting other Bolt model years, and tell me if there are any Park Outside or Do Not Drive warnings and what the dealer fix is."*
   - **Neo4j Graph contributes:** `2022 Bolt EUV` ←`AFFECTS`— `DP22005` —`LED_TO`→ `22V-063` —`AFFECTS`→ `2018–2019 Bolt EV` lineage.
   - **Qdrant Hybrid contributes:** Detailed battery/fire risk narrative, official dealer remedy, and deterministic urgent advisory flags (`DO_NOT_DRIVE` / `PARK_OUTSIDE`).
