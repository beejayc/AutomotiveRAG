# Sprint 3 Walkthrough — Microsoft Presidio PII Scrubber & Safety Guardrails

## What Was Built (Plain English)
- **Built the local Microsoft Presidio PII scrubber (`src/rag/guardrails/pii_scrubber.py`):** Uses Presidio `AnalyzerEngine` + `AnonymizerEngine` with custom `PatternRecognizer`s for 17-character VINs (`US_VIN`) and street-level addresses (`STREET_ADDRESS`), replacing detected PII with PRD §6.5 placeholders (`[REDACTED_NAME]`, `[REDACTED_EMAIL]`, `[REDACTED_PHONE]`, `[REDACTED_VIN]`, `[REDACTED_ADDRESS]`).
- **Protected automotive & state utility with a deterministic allow-list:** Preserves all 8 target OEMs, common makes/models (`Ford F-150`, `Hyundai Santa Fe`, `Lincoln`, `Subaru Outback`, `Tesla Model 3`, `Honda Civic`, `Toyota Camry`), NHTSA campaign IDs (`23V-651`), OBD-II codes (`P0301`), and all 50 U.S. states/abbreviations while still catching personal names, emails, phones, VINs, and street addresses.
- **Auto-detects installed spaCy models cleanly:** Picks `en_core_web_sm` (Docker/Railway) or `en_core_web_md`/`en_core_web_lg` (local dev) without triggering runtime downloads, and exposes `is_loaded` for the `/health` probe.
- **Built the deterministic Urgent Advisory Banner verifier & `ResponseGuardrailPipeline` (`src/rag/guardrails/safety_validator.py`):** Scrubs `human_summary`, `detailed_markdown`, and `owner_report` complaint excerpts, guarantees any `DO_NOT_DRIVE` or `PARK_OUTSIDE` recall + campaign ID appears prominently at the top of `human_summary`, and runs the pluggable `SafetyDecisionChecker` to block fabricated DIY mechanical repair instructions.

## Files Created / Modified
- [src/rag/guardrails/__init__.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/guardrails/__init__.py) — Package exports for `PresidioPIIScrubber`, `verify_urgent_advisory_banner`, `ResponseGuardrailPipeline`, and `GuardrailValidationResult`.
- [src/rag/guardrails/pii_scrubber.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/guardrails/pii_scrubber.py) — Local Presidio PII scrubber with custom VIN & street-address recognizers and `AUTOMOTIVE_ALLOW_LIST`.
- [src/rag/guardrails/safety_validator.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/src/rag/guardrails/safety_validator.py) — `verify_urgent_advisory_banner`, `GuardrailValidationResult`, and `ResponseGuardrailPipeline`.
- [tests/rag/test_guardrails.py](file:///home/nilanhome/Documents/Projects/AutomotiveRAG/tests/rag/test_guardrails.py) — 21 release-gate tests covering 12 adversarial PII leakage cases (0 leaks), 6 automotive/state no-over-redaction cases, urgent banner enforcement, and DIY repair blocking.

## How It Works (Quick Flow)
```mermaid
flowchart LR
    DRAFT["Draft human_summary +\ndetailed_markdown + owner_report items"] --> PII["1. PresidioPIIScrubber\n(PERSON / EMAIL / PHONE / US_VIN / STREET_ADDRESS\n+ Automotive & State Allow-List)"]
    PII --> BANNER["2. verify_urgent_advisory_banner\nAuto-prepends DO NOT DRIVE / PARK OUTSIDE\n+ Campaign ID if missing"]
    BANNER --> DIY["3. SafetyDecisionChecker\nBlocks fabricated DIY mechanical repair steps"]
    DIY --> OUT["GuardrailValidationResult\n(is_valid, pii_redactions_applied, issues)"]
```

## Verification & Test Results
- `uv run pytest tests/rag/test_guardrails.py -v` → **21 passed, 0 failed** (2.90s; 0 raw PII leaks, 0 false automotive redactions, 100% urgent banner enforcement)
- `uv run pytest tests/rag/ -v` → **52 passed, 0 failed** (Sprints 0–3 combined; 3.28s)

## How You Can Review / Test It Locally
Run the Sprint 3 mandatory release-gate suite:
```bash
uv run pytest tests/rag/test_guardrails.py -v
```
Quick interactive scrub check:
```bash
uv run python -c "from rag.guardrails import PresidioPIIScrubber; s = PresidioPIIScrubber(); print(s.scrub('Owner John Miller at 742 Evergreen Terrace reported 2022 Ford F-150 recall 23V-651 on VIN 1FTEW1EP5NFA12345 in California.'))"
```

## Ready for Next Sprint?
- [x] Zero PII leakage across 12 adversarial test cases (names, emails, phones, street addresses, 17-char VINs, mixed narratives).
- [x] Zero over-redaction of automotive makes/models, NHTSA campaign IDs, OBD-II codes, and U.S. states.
- [x] 100% deterministic `DO_NOT_DRIVE` / `PARK_OUTSIDE` banner verification.
- [x] DIY repair guardrail integrated via `SafetyDecisionChecker` protocol.
- **Notes for Sprint 4:**
  - `response_validator_node` in Sprint 4 can invoke `await guardrail_pipeline.validate(...)` directly and check `result.is_valid` / `result.issues` to trigger the max-1 repair loop back to `response_drafter`.
  - Local `.venv` uses `en_core_web_lg`; in Sprint 7's `Dockerfile` we will pre-download `en_core_web_sm` and `PresidioPIIScrubber` will pick it automatically.
