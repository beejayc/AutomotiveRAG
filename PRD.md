# Product Requirements Document: AutoSafety Intelligence (Public Proof-of-Concept)

| Document Metadata | Details |
|---|---|
| **Product Name** | AutoSafety Intelligence |
| **Release Stage** | Phase 1 — Open Public Proof-of-Concept (PoC) |
| **Document Status** | Draft for Executive & Stakeholder Review |
| **Last Updated** | December 4, 2026 |
| **Target Audience** | Product Leadership, Executive Stakeholders, Safety & Legal Reviewers, Go-To-Market Partners |

---

## 1. Executive Summary & Product Vision

### 1.1 Executive Summary
Vehicle safety information in the United States is publicly available, yet practically inaccessible to the people who need it most. Critical records—federal safety recalls, active defect investigations, manufacturer dealer service bulletins, owner-reported crash and fire incidents, and diagnostic trouble codes—are scattered across disconnected government portals, dense legal notices, and unindexed technical PDFs.

**AutoSafety Intelligence** is a unified, conversational automotive safety and diagnostic research product that brings these authoritative public records together into a single, plain-language experience. By entering a 17-character Vehicle Identification Number (VIN), a make/model/year, a dashboard trouble code, or a plain-English symptom, users receive instant, source-backed answers that clearly separate official federal remedies from unverified consumer reports.

The **Phase 1 Open Public Proof-of-Concept (PoC)** delivers comprehensive coverage across **2018–2026 model years for 8 high-volume automakers** (Toyota, Honda, Ford, Chevrolet, Tesla, Hyundai, Kia, and Subaru). It is designed to prove user value, validate strict safety and privacy guardrails, and establish trust with everyday drivers, used-car buyers, service professionals, and safety analysts before expanding to full market coverage and commercial offerings.

### 1.2 Product Vision
> **Make authoritative vehicle safety, recall, and diagnostic intelligence as effortless, trustworthy, and transparent as checking the weather—empowering every driver, buyer, technician, and fleet operator to make safer, better-informed vehicle decisions.**

---

## 2. Problem Statement & Business Opportunity

### 2.1 The Customer Problem
Today, answering a basic vehicle safety question—such as *"Is my 2022 Ford F-150 safe to park in my garage?"* or *"Are other owners seeing transmission shudder on a 2021 Hyundai Santa Fe, and is there a dealer fix?"*—requires navigating a fragmented, error-prone maze:
- **Fragmented Public Records:** Recalls, federal investigations, Technical Service Bulletins (TSBs), consumer complaints, and diagnostic trouble codes live in separate public repositories with inconsistent vehicle naming, mismatched campaign identifiers, and non-standardized formats.
- **Dangerous Misinformation & Unverified Advice:** Drivers searching online for symptoms or check-engine codes frequently encounter unverified forum guesses, outdated articles, or unsafe do-it-yourself (DIY) repair advice that conflates speculation with official automaker fixes.
- **Hidden Cross-Model Risks:** Automakers frequently share engines, transmissions, and electric drive units across multiple nameplates. When a defect emerges in one model, owners and buyers of sister models rarely see the connected risk.
- **High Friction for Urgent Alerts:** Critical consumer warnings—such as federal **Do Not Drive** and **Park Outside** advisories—are easy to miss inside dense recall summaries, delaying life-saving action.
- **Unstructured Consumer Noise:** Raw consumer complaint logs contain tens of thousands of duplicative entries, unrelated equipment reports (such as tires or child seats), and accidentally exposed personal information.

### 2.2 Business Opportunity
- **High-Intent Consumer Demand:** Millions of U.S. vehicle owners, used-car shoppers, and independent repair shops search for recall status, reliability trends, and check-engine explanations every month.
- **Trust as a Differentiator:** Unlike generic web search or unverified enthusiast forums, a product built exclusively on verified government and standardized automotive records—with strict safety guardrails and clickable official citations—creates a defensible trust moat.
- **Clear Commercial Expansion Path:** Demonstrating high accuracy, safety compliance, and user engagement in an open public PoC establishes a direct runway into B2B commercial products for fleet risk management, automotive dealerships, used-car marketplaces, extended warranty underwriters, and independent service networks.

---

## 3. Target Personas & Jobs-to-be-Done

### Persona 1: Everyday Vehicle Owners & Used-Car Buyers
- **Profile:** Non-technical consumers who own a modern vehicle or are evaluating a pre-owned purchase (2018–2026).
- **Pain Points:** Overwhelmed by technical jargon; worried about hidden safety defects, fire/crash risks, or costly out-of-warranty repairs; unsure whether a warning light requires immediate towing or a routine visit.
- **Jobs-to-be-Done:**
  - *"When I enter my VIN or vehicle model, immediately tell me if there are urgent safety recalls—especially Do Not Drive or Park Outside warnings—and what the dealer must fix for free."*
  - *"Before I buy a used car, show me its recall history, any open federal investigations, and whether owners frequently report serious problems like stalling, brake loss, or engine fires."*
  - *"When my check-engine light displays a code, explain what it means in plain English and tell me if there is a known dealer bulletin or recall linked to it."*

### Persona 2: Service Advisors & Independent Technicians
- **Profile:** Front-desk service advisors and mechanics at independent repair shops who service multiple makes without paying for every automaker's proprietary portal.
- **Pain Points:** Waste billable time hunting through NHTSA bulletins, cross-referencing diagnostic trouble codes to known factory issues, and explaining to customers why a symptom may be covered by a federal recall or manufacturer bulletin.
- **Jobs-to-be-Done:**
  - *"When a customer describes an intermittent symptom or brings in an OBD-II trouble code, quickly surface matching manufacturer Technical Service Bulletins (with direct links to the official PDFs) and related recall campaigns."*
  - *"Help me verify whether a customer's issue is already under an open federal investigation or covered by an official automaker remedy so I can advise them accurately."*

### Persona 3: Fleet Managers & Automotive Safety Risk Analysts
- **Profile:** Operations leaders managing commercial vehicle fleets, insurance risk analysts, and automotive safety researchers.
- **Pain Points:** Manually aggregating incident counts, crash/fire severity, recall completion rates, and cross-model powertrain exposure across spreadsheets takes days and risks missing emerging defect clusters.
- **Jobs-to-be-Done:**
  - *"Compare safety incident trends (crashes, fires, injuries, and average failure mileage) across specific vehicle models and components to spot emerging reliability risks early."*
  - *"Trace which federal investigations led to official recalls, check recall completion progress, and identify sister models sharing the same powertrain that may carry related exposure."*

---

## 4. Product Scope & Coverage (Phase 1 Public PoC)

### 4.1 In-Scope Coverage

| Coverage Dimension | Phase 1 Public PoC Scope |
|---|---|
| **Model Years** | **2018–2026** (9 model years of modern vehicles) |
| **Automakers (8 High-Volume Makes)** | **Toyota, Honda, Ford, Chevrolet, Tesla, Hyundai, Kia, Subaru** (~800–1,200 distinct vehicle make/model/year configurations, including EV variants) |
| **Official Federal Safety Recalls** | **100% of in-scope vehicle recalls** (~1,500–2,500 campaigns), including defect descriptions, safety consequences, official remedies, automaker part numbers, completion rates, official NHTSA links, and urgent **Do Not Drive** / **Park Outside** flags |
| **Manufacturer Service Bulletins (TSBs)** | **100% of in-scope deduplicated dealer communications** (~15,000–30,000 bulletins), including bulletin IDs, software/campaign references, summaries, and direct links to official NHTSA-hosted PDFs |
| **Federal Defect Investigations** | **100% of in-scope NHTSA investigations** (~114–150 open and closed actions across Preliminary Evaluations, Engineering Analyses, Recall Queries, Defect Petitions, and related actions), linked directly to any recalls they triggered |
| **Owner-Reported Safety Incidents** | **Full statistical trend coverage** across 2020–2026 filings (total reports, crashes, fires, injuries, fatalities, tows, medical attention, and failure mileage) + **searchable individual narratives** for all crash/fire/injury/fatality reports (2020–2026) and all recent owner reports (2024–2026; ~75,000–110,000 unique reports) |
| **Diagnostic Trouble Codes (OBD-II)** | **9,533 standardized generic trouble codes** covering Powertrain, Chassis, Body, and Network systems (including Hybrid/EV subsystems), with plain-language descriptions, symptoms, common causes, and affected vehicle systems |
| **Vehicle & Powertrain Specifications** | Official EPA vehicle classes, fuel types, drive types, fuel economy ranges, and shared-powertrain relationships across models within the same automaker |
| **Instant VIN Lookup** | Real-time decoding of any valid 17-character VIN via the official federal vehicle registry to resolve Make, Model, Series, and Model Year into the safety experience |

### 4.2 Explicitly Out-of-Scope for Phase 1
- **Automakers outside the initial 8 makes** (e.g., Nissan, Jeep, BMW, Mercedes-Benz, Volkswagen, Ram, GMC, Mazda) and **model years prior to 2018**.
- **Non-vehicle safety records:** Standalone aftermarket tires, child car seats, and non-vehicle equipment recalls or complaints.
- **VIN-specific dealer repair history or warranty status:** Phase 1 resolves a VIN to its exact vehicle configuration (make, model, series, model year) and displays all safety records applicable to that configuration; confirming whether a *specific physical vehicle* has already had a recall repair completed remains directed to NHTSA.gov/recalls or an authorized dealer.
- **Step-by-step DIY mechanical repair instructions or torque specifications:** The product provides diagnostic context and official recall/bulletin summaries, not shop repair manuals.
- **User accounts, saved garages, email/SMS recall alerts, and paid subscriptions** (deferred to Phases 2 and 3).
- **Non-U.S. regulatory jurisdictions** (Phase 1 is strictly U.S. federal safety records).

---

## 5. Core Capabilities & Key User Journeys

### Capability 1: Instant VIN & Vehicle Safety Lookup
- **User Journey:** A user enters a 17-character VIN (or selects/types a Year, Make, and Model, even with casual formatting such as *"2022 F150"* or *"2023 CRV"*). The product resolves the exact vehicle configuration—including distinguishing electric variants (e.g., Blazer EV vs. Blazer) and series designations (e.g., Silverado 1500)—and presents a structured safety overview.
- **Acceptance Criteria:**
  - Valid 17-character VINs for in-scope vehicles resolve cleanly to the matching make, model, and model year without requiring the user to re-type vehicle details.
  - Common spelling and spacing variations (e.g., `F150` / `F-150`, `CRV` / `CR-V`) are recognized seamlessly.
  - If a valid VIN belongs to an out-of-scope automaker or pre-2018 model year, the product clearly displays the decoded vehicle identity and transparently informs the user that safety records for that vehicle are outside Phase 1 coverage.
  - Every VIN lookup includes a clear reminder to verify individual vehicle recall completion status on NHTSA.gov/recalls.

### Capability 2: Urgent Safety Advisory & Official Recall Briefing
- **User Journey:** A user asks about recalls for a vehicle, a specific recall campaign number (e.g., `24V-031`), an automaker campaign number, or an OEM part number. The product returns the exact defect, safety risk, official free remedy, affected vehicle range, recall completion rate (where available), and a direct link to the official NHTSA recall page.
- **Acceptance Criteria:**
  - Any recall flagged as **Do Not Drive** or **Park Outside** triggers a prominent, high-contrast urgent safety banner at the top of the response before any secondary commentary.
  - Official recall remedies are presented accurately and completely, never truncated mid-instruction or blended with unverified owner commentary.
  - Both 6-character and 9-character NHTSA campaign formats are recognized interchangeably.

### Capability 3: Diagnostic Trouble Code (OBD-II) & Symptom Research
- **User Journey:** A driver or technician enters a check-engine code (e.g., `P0301`) or describes a symptom (e.g., *"transmission shudder on acceleration"* or *"phantom braking"*). The product explains the code in plain language—including affected vehicle system, common symptoms, and likely causes—and cross-references relevant dealer service bulletins, recalls, and owner-reported incidents mentioning that code or component.
- **Acceptance Criteria:**
  - Entering any of the 9,533 standardized generic codes returns its plain-language title, system classification, common symptoms, and likely causes.
  - When paired with an in-scope vehicle, the product surfaces related dealer TSBs (with official PDF links), applicable recalls, and relevant owner-reported complaint patterns without asserting an unverified diagnosis.

### Capability 4: Dealer Technical Service Bulletin (TSB) Discovery
- **User Journey:** A service advisor or informed owner searches for known automaker bulletins for a specific vehicle, component, or manufacturer bulletin ID. The product surfaces deduplicated, concise bulletin summaries with communication type, issue date, software/campaign identifiers, and a clickable link to the official NHTSA bulletin PDF.
- **Acceptance Criteria:**
  - Duplicate multi-model entries are consolidated so users see one clean record per official bulletin rather than dozens of repetitive listings.
  - Every surfaced bulletin includes its official NHTSA ID, manufacturer document ID, and a direct link to the official PDF document.

### Capability 5: Federal Investigation & Recall Traceability
- **User Journey:** A used-car buyer or safety analyst asks whether a vehicle or component is under federal scrutiny. The product displays open and closed NHTSA investigations (clearly labeling investigation stage such as Preliminary Evaluation or Engineering Analysis, open/closed status, and dates) and explicitly connects investigations to any official safety recalls they produced.
- **Acceptance Criteria:**
  - Open vs. closed investigation status is unambiguously displayed.
  - Investigations that resulted in an official recall display a verified, clickable link to the corresponding recall campaign.

### Capability 6: Owner-Reported Defect Trends & Cross-Model Risk Insights
- **User Journey:** A buyer or fleet analyst asks about common owner complaints, crash/fire severity, typical failure mileage, or whether related models share the same powertrain risk. The product summarizes aggregate incident counts (reports, crashes, fires, injuries, fatalities, tows, and average reported mileage when available) alongside representative anonymized owner narratives, and highlights sister models from the same automaker that share the same engine/drivetrain or electric drive architecture.
- **Acceptance Criteria:**
  - Aggregate complaint statistics clearly note when mileage data is sparse or unreported (reflecting that most consumer filings omit mileage) and never double-count multi-component complaints as separate vehicle totals.
  - Shared-powertrain insights strictly match verified same-automaker configurations (never conflating unrelated gas and electric platforms).
  - Autonomous-vehicle fleet operator reports are preserved for safety context without being mischaracterized as private individual consumer ownership.

---

## 6. Safety, Trust, Privacy & Governance Requirements

Because automotive safety guidance directly impacts human life and physical property, trust and safety requirements are **non-negotiable release blockers**.

### 6.1 Strict Source Authority Separation
Every answer and citation must visibly classify information into one of four distinct authority tiers—never blurring them together:
1. **Official Safety Record** *(Federal Recalls & NHTSA Investigations)* — Authoritative defect findings and official remedies.
2. **Manufacturer Dealer Bulletin** *(TSBs & Automaker Communications)* — Official technical guidance issued to dealerships; not a mandatory safety recall.
3. **Diagnostic Reference** *(Standardized OBD-II Trouble Codes)* — General automotive diagnostic definitions and common causes.
4. **Unverified Owner Report** *(Consumer Complaints)* — Self-reported driver experiences useful for identifying patterns; explicitly labeled as unverified and not an official defect determination.

### 6.2 Prominent Urgent Safety Alerts
- Any response involving a recall with an active **Do Not Drive** or **Park Outside** advisory must display an unmistakable, top-of-response safety warning advising immediate action (e.g., do not drive the vehicle, park outdoors away from structures, and contact an authorized dealership or towing service immediately).

### 6.3 Zero Fabricated Repair Instructions
- The product must **never** invent, improvise, or synthesize step-by-step repair procedures, part-replacement guides, or unofficial workarounds.
- Official recall remedies must be grounded strictly in verified NHTSA recall records.
- For non-recall symptoms or trouble codes, the product provides factual context and directs users to consult an authorized dealership or certified automotive technician for inspection and repair.

### 6.4 Clear Abstention & Scope Honesty
- If a user asks about a vehicle outside the 2018–2026 / 8-automaker PoC scope, or asks a question for which no verified records exist, the product must **explicitly abstain**—stating clearly what is not covered or not found—rather than speculating or filling gaps with general assumptions.

### 6.5 Consumer Privacy & Personal Information Redaction
- Consumer complaint narratives frequently contain sensitive personal details submitted by vehicle owners. Before any owner report is made searchable or displayed:
  - All personal names, email addresses, phone numbers, street addresses, full 17-character VINs embedded in complaint text, identification numbers, consumer cities, and dealer phone numbers must be scrubbed and replaced with neutral placeholders (e.g., `[REDACTED_NAME]`, `[REDACTED_PHONE]`, `[REDACTED_EMAIL]`, `[REDACTED_VIN]`).
  - Geographic state, vehicle make/model/year, safety components, and public identifiers remain intact for safety utility.
  - Every data refresh must pass an automated **zero-leakage privacy audit** before publication.

### 6.6 Verifiable Source Attribution
- Every factual claim must be backed by clickable, inspectable source citations showing the exact official record identifier (NHTSA Campaign ID, Investigation Action Number, TSB NHTSA ID, Complaint ID, or OBD-II Code) and direct links to official NHTSA recall pages or TSB PDFs where available.

---

## 7. Success Metrics & KPIs

### 7.1 Product Adoption & Engagement (Public PoC)
| Metric | Target (First 60 Days Post-Launch) |
|---|---|
| **Weekly Active Users (WAU)** | ≥ 1,000 unique visitors during public demo period |
| **VIN Lookup Completion Rate** | ≥ 85% of valid in-scope VIN submissions return a complete safety briefing |
| **Citation Click-Through Rate** | ≥ 25% of sessions click at least one official NHTSA recall link or TSB PDF |
| **User Helpfulness Rating** | ≥ 80% positive ("Helpful") feedback on answered safety queries |

### 7.2 Answer Trust & Safety Accuracy (Release Gates)
| Metric | Mandatory Launch Gate |
|---|---|
| **Urgent Advisory Recall Rate** | **100%** of queries matching a `Do Not Drive` or `Park Outside` recall surface the urgent warning banner |
| **Source Authority Separation Compliance** | **100%** of responses clearly distinguish official remedies from unverified owner reports in evaluation benchmarks |
| **Zero Fabricated Repair Instructions** | **0%** incidence of invented DIY repair procedures across safety test suites |
| **Grounded Citation Accuracy** | **≥ 98%** of cited campaign IDs, investigation numbers, bulletin IDs, and links accurately match official source records |
| **Out-of-Scope Abstention Accuracy** | **≥ 95%** of out-of-scope vehicle or unsupported queries receive an honest, clear abstention |

### 7.3 Privacy & Data Integrity Compliance (Release Gates)
| Metric | Mandatory Launch Gate |
|---|---|
| **Consumer PII Leakage** | **0** exposed raw emails, phone numbers, or 17-character consumer VINs across 100% of published owner narratives |
| **Investigation-to-Recall Link Integrity** | **≥ 98%** verified linkage accuracy between federal investigations and their resulting in-scope recalls |
| **Duplicate Bulletin Elimination** | **100%** deduplication of multi-vehicle TSB filings by official NHTSA ID |

### 7.4 Public Demo Readiness
| Metric | Target |
|---|---|
| **End-to-End Response Experience** | Fast, conversational response turnaround suitable for live public demos without frustrating wait times |
| **Public Availability** | ≥ 99% uptime during public showcase and stakeholder evaluation windows |
| **Abuse & Cost Stability** | Zero service disruptions from automated scraping or bursty public traffic |

---

## 8. Business Risks, Assumptions & Mitigations

| Risk / Assumption | Business Impact | Mitigation Strategy |
|---|---|---|
| **Product Liability & Safety Misinterpretation** | Users might treat diagnostic summaries or owner complaints as certified mechanical advice or definitive proof that a vehicle has no open recalls. | Display persistent, plain-language legal and safety disclaimers; enforce strict four-tier authority labeling; never generate DIY repair instructions; direct users to NHTSA.gov/recalls and certified technicians for final verification and repairs. |
| **Data Freshness Lag** | Public government safety files are updated on periodic schedules (not minute-by-minute), creating a brief window where a brand-new recall may not yet appear in the PoC snapshot. | Prominently display the exact **"Data Last Updated"** date on every page and briefing; establish a repeatable scheduled refresh cadence; link directly to live NHTSA.gov recall lookup for up-to-the-minute checks. |
| **Public-Access Traffic Spikes & Abuse** | Because Phase 1 is an open public PoC with no login barrier, bots, scrapers, or viral traffic spikes could degrade availability or inflate operating costs. | Enforce fair-use rate limits per visitor session, automated abuse protection, and graceful throttling messages that preserve service quality for legitimate users. |
| **Incomplete Consumer-Submitted Fields** | Owner complaints frequently omit mileage (~85% blank) or use vague component labels (~10% "Unknown or Other"), which could mislead users if presented naively. | Explicitly disclose sample sizes and missing-mileage caveats in trend summaries; exclude vague "Unknown" categories from top defect rankings. |
| **Third-Party Diagnostic Reference Licensing** | Standardized OBD-II code descriptions sourced from community reference datasets may carry licensing terms that restrict commercial resale. | Confirm commercial licensing terms prior to Phase 3 monetization, and maintain an open-licensed fallback dataset as a contingency. |
| **VIN-Level vs. Model-Level Recall Nuance** | A recall may apply to a subset of production dates or trim packages within a model year, causing a user to wonder if their exact car is affected. | Clearly label VIN lookup results as *"Applies to this vehicle's make/model/year — verify your specific VIN's open recall status at NHTSA.gov/recalls."* |

---

## 9. Phased Roadmap

### Phase 1: Open Public Proof-of-Concept (Current Release)
- **Objective:** Validate user demand, conversational trust, safety guardrails, and privacy compliance with an open, no-login public web experience.
- **Scope:**
  - 8 high-volume automakers (Toyota, Honda, Ford, Chevrolet, Tesla, Hyundai, Kia, Subaru), model years 2018–2026.
  - Full official recalls (with Do Not Drive / Park Outside alerts), dealer TSBs (with PDF links), federal investigations (linked to recalls), OBD-II trouble codes, EPA vehicle specs, shared-powertrain insights, high-signal owner reports, and instant 17-character VIN lookup.
  - Full consumer PII redaction and verifiable citation experience.
- **Exit Criteria:** Achieve all Launch Gate targets in Section 7 (100% urgent alert recall, 0% PII leakage, 0% fabricated repairs, ≥ 80% user helpfulness) and validate top user workflows across all three personas.

### Phase 2: Full U.S. Market Coverage & Proactive Owner Tools
- **Objective:** Expand from a targeted PoC into a comprehensive, everyday consumer and technician destination across the entire U.S. passenger vehicle market.
- **Planned Additions:**
  - **All Major Automakers & Deeper History:** Expand to all U.S.-market passenger vehicle brands and broader model-year coverage (e.g., 2010–present), plus tire and child-seat safety records.
  - **Automated Continuous Refreshes:** Scheduled weekly/daily safety record updates to minimize data freshness lag.
  - **Personal Garage & Proactive Alerts:** Optional user accounts allowing owners and used-car shoppers to save VINs and receive instant notifications when a new recall, urgent advisory, or federal investigation is opened for their vehicle.
  - **Direct Open-Recall Verification:** Seamless integration with live VIN-specific open-recall status checks.

### Phase 3: Commercial, Fleet & Partner Offerings
- **Objective:** Monetize trusted automotive safety intelligence through B2B subscriptions and partner integrations.
- **Planned Offerings:**
  - **Fleet Safety & Risk Workbench:** Portfolio-level dashboards monitoring thousands of fleet VINs for urgent advisories, emerging defect clusters, shared-powertrain exposure, and recall completion compliance.
  - **Service Shop & Dealership Co-Pilot:** High-throughput diagnostic and TSB lookup workspaces tailored for independent repair networks and service advisors (with commercially cleared diagnostic reference licensing).
  - **Used-Car Marketplace & Underwriting Partnerships:** White-label vehicle safety report cards and risk scoring embedded into pre-owned vehicle listings, automotive lenders, and extended-warranty providers.
