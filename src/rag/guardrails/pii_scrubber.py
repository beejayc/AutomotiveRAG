"""Local Microsoft Presidio PII scrubber with VIN recognizer and automotive allow-list."""

from __future__ import annotations

import re
from typing import Any

import spacy
from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

from rag.config import TARGET_OEMS

# 17-char VIN excluding I, O, Q and requiring at least one digit (avoids 17-letter English words)
_VIN_PATTERN = Pattern(
    name="us_vin_pattern",
    regex=r"\b(?=[A-HJ-NPR-Z0-9]{17}\b)(?=[A-HJ-NPR-Z0-9]*\d)[A-HJ-NPR-Z0-9]{17}\b",
    score=0.95,
)

# Street-level U.S. addresses (e.g. "742 Evergreen Terrace", "1234 Oak Street", "500 W Main Ave")
_STREET_ADDRESS_PATTERN = Pattern(
    name="us_street_address_pattern",
    regex=(
        r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?"
        r"[A-Za-z0-9][A-Za-z0-9.'-]*(?:\s+[A-Za-z0-9.'-]+){0,3}\s+"
        r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|"
        r"Drive|Dr\.?|Lane|Ln\.?|Court|Ct\.?|Way|Parkway|Pkwy\.?|"
        r"Circle|Cir\.?|Place|Pl\.?|Terrace|Ter\.?|Trail|Trl\.?)\b"
    ),
    score=0.90,
)

# Deterministic regex guards for entities that must NEVER be redacted
_NHTSA_CAMPAIGN_RE = re.compile(r"^\d{2}[VECT]-?\d{3,6}$", re.IGNORECASE)
_OBD_DTC_RE = re.compile(r"^[PBCU][0-9]{4}$", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"^\[REDACTED_[A-Z_]+\]$")
_STREET_HINT_RE = re.compile(
    r"\d+\s+.*(?:street|st\.?|avenue|ave\.?|road|rd\.?|boulevard|blvd\.?|"
    r"drive|dr\.?|lane|ln\.?|court|ct\.?|way|parkway|pkwy\.?|circle|cir\.?|"
    r"place|pl\.?|terrace|ter\.?|trail|trl\.?)",
    re.IGNORECASE,
)

_US_STATES_AND_ABBRS: frozenset[str] = frozenset(
    {
        "ALABAMA", "ALASKA", "ARIZONA", "ARKANSAS", "CALIFORNIA", "COLORADO",
        "CONNECTICUT", "DELAWARE", "FLORIDA", "GEORGIA", "HAWAII", "IDAHO",
        "ILLINOIS", "INDIANA", "IOWA", "KANSAS", "KENTUCKY", "LOUISIANA",
        "MAINE", "MARYLAND", "MASSACHUSETTS", "MICHIGAN", "MINNESOTA",
        "MISSISSIPPI", "MISSOURI", "MONTANA", "NEBRASKA", "NEVADA",
        "NEW HAMPSHIRE", "NEW JERSEY", "NEW MEXICO", "NEW YORK",
        "NORTH CAROLINA", "NORTH DAKOTA", "OHIO", "OKLAHOMA", "OREGON",
        "PENNSYLVANIA", "RHODE ISLAND", "SOUTH CAROLINA", "SOUTH DAKOTA",
        "TENNESSEE", "TEXAS", "UTAH", "VERMONT", "VIRGINIA", "WASHINGTON",
        "WEST VIRGINIA", "WISCONSIN", "WYOMING", "DISTRICT OF COLUMBIA",
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI",
        "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI",
        "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC",
        "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
        "VT", "VA", "WA", "WV", "WI", "WY", "DC", "US", "USA", "UNITED STATES",
    }
)

_AUTOMOTIVE_TERMS_ALLOWLIST: frozenset[str] = frozenset(
    {
        # Target OEMs + common makes/sub-brands frequently tagged as PERSON/ORG
        *TARGET_OEMS,
        "LINCOLN", "LEXUS", "ACURA", "GENESIS", "CHEVY", "NHTSA", "VPIC", "EPA",
        # Common models & trims
        "F-150", "F150", "F-250", "F-350", "MUSTANG", "MACH-E", "BRONCO",
        "EXPLORER", "ESCAPE", "EXPEDITION", "RANGER", "MAVERICK", "EDGE",
        "CAMRY", "COROLLA", "RAV4", "HIGHLANDER", "TACOMA", "TUNDRA", "PRIUS",
        "SIENNA", "4RUNNER", "SEQUOIA", "VENZA", "AVALON", "C-HR",
        "CIVIC", "ACCORD", "CR-V", "CRV", "HR-V", "PILOT", "ODYSSEY",
        "PASSPORT", "RIDGELINE", "FIT", "INSIGHT",
        "SILVERADO", "SILVERADO 1500", "EQUINOX", "BLAZER", "BLAZER EV",
        "MALIBU", "TAHOE", "SUBURBAN", "TRAVERSE", "COLORADO", "BOLT", "CAMARO",
        "MODEL 3", "MODEL Y", "MODEL S", "MODEL X", "CYBERTRUCK",
        "SANTA FE", "SANTA CRUZ", "ELANTRA", "SONATA", "TUCSON", "PALISADE",
        "KONA", "VENUE", "IONIQ", "IONIQ 5", "IONIQ 6",
        "TELLURIDE", "SORENTO", "SPORTAGE", "SOUL", "FORTE", "K5", "SELTOS",
        "CARNIVAL", "NIRO", "EV6", "EV9", "STINGER",
        "OUTBACK", "FORESTER", "CROSSTREK", "IMPREZA", "ASCENT", "LEGACY",
        "WRX", "BRZ", "SOLTERRA",
        # Safety / automotive terms
        "TAKATA", "BOSCH", "BREMBO", "CONTINENTAL", "DELPHI", "DENSO", "ZF",
        "DO NOT DRIVE", "PARK OUTSIDE", "RECALL", "TSB", "OBD-II",
    }
)

AUTOMOTIVE_ALLOW_LIST: frozenset[str] = _AUTOMOTIVE_TERMS_ALLOWLIST | _US_STATES_AND_ABBRS

_TARGET_ENTITIES: list[str] = [
    "PERSON",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_VIN",
    "STREET_ADDRESS",
    "LOCATION",
]

_OPERATORS: dict[str, OperatorConfig] = {
    "PERSON": OperatorConfig("replace", {"new_value": "[REDACTED_NAME]"}),
    "EMAIL_ADDRESS": OperatorConfig("replace", {"new_value": "[REDACTED_EMAIL]"}),
    "PHONE_NUMBER": OperatorConfig("replace", {"new_value": "[REDACTED_PHONE]"}),
    "US_VIN": OperatorConfig("replace", {"new_value": "[REDACTED_VIN]"}),
    "STREET_ADDRESS": OperatorConfig("replace", {"new_value": "[REDACTED_ADDRESS]"}),
    "LOCATION": OperatorConfig("replace", {"new_value": "[REDACTED_ADDRESS]"}),
}


def _select_spacy_model(preferred: str | None = None) -> str:
    """Pick an installed English spaCy model without triggering runtime downloads."""
    installed = set(spacy.util.get_installed_models())
    if preferred and preferred in installed:
        return preferred
    for candidate in ("en_core_web_sm", "en_core_web_md", "en_core_web_lg"):
        if candidate in installed:
            return candidate
    raise RuntimeError(
        "No English spaCy model installed (expected en_core_web_sm, en_core_web_md, "
        "or en_core_web_lg). Install one via `python -m spacy download en_core_web_sm`."
    )


def _is_allowlisted_span(span_text: str, entity_type: str) -> bool:
    """Return True if a detected span is an automotive/state term that must stay intact."""
    cleaned = span_text.strip()
    if not cleaned:
        return True

    upper = cleaned.upper()
    if _PLACEHOLDER_RE.match(upper):
        return True
    if _NHTSA_CAMPAIGN_RE.match(upper) or _OBD_DTC_RE.match(upper):
        return True
    if upper in AUTOMOTIVE_ALLOW_LIST:
        return True

    # For multi-word spans like "Ford F-150", "Tesla Model 3", or "Hyundai Santa Fe",
    # allow if the tokens can be completely covered by allow-listed 1..3 word phrases,
    # NHTSA campaign IDs, OBD-II DTCs, or model years (1990-2035).
    tokens = [tok.strip(".,;:()") for tok in upper.split() if tok.strip(".,;:()")]
    if tokens:
        idx = 0
        covered = True
        while idx < len(tokens):
            matched_len = 0
            for span_len in (3, 2, 1):
                if idx + span_len <= len(tokens):
                    phrase = " ".join(tokens[idx : idx + span_len])
                    if phrase in AUTOMOTIVE_ALLOW_LIST:
                        matched_len = span_len
                        break
            if matched_len > 0:
                idx += matched_len
                continue
            tok = tokens[idx]
            if (
                _NHTSA_CAMPAIGN_RE.match(tok)
                or _OBD_DTC_RE.match(tok)
                or (tok.isdigit() and 1990 <= int(tok) <= 2035)
            ):
                idx += 1
                continue
            covered = False
            break
        if covered:
            return True

    # Only redact spaCy LOCATION spans that look like street-level addresses.
    # Preserves state/city/region geographic context per PRD §6.5.
    if entity_type == "LOCATION" and not _STREET_HINT_RE.search(cleaned):
        return True

    return False


class PresidioPIIScrubber:
    """Deterministic local PII scrubber powered by Microsoft Presidio."""

    def __init__(
        self,
        *,
        spacy_model: str | None = None,
        score_threshold: float = 0.35,
    ) -> None:
        self.spacy_model_name = _select_spacy_model(spacy_model)
        self.score_threshold = score_threshold

        nlp_config: dict[str, Any] = {
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": self.spacy_model_name}],
        }
        nlp_engine = NlpEngineProvider(nlp_configuration=nlp_config).create_engine()
        self._analyzer = AnalyzerEngine(
            nlp_engine=nlp_engine,
            supported_languages=["en"],
        )

        # Register custom 17-char VIN and US street-address recognizers
        vin_recognizer = PatternRecognizer(
            supported_entity="US_VIN",
            patterns=[_VIN_PATTERN],
            supported_language="en",
        )
        street_recognizer = PatternRecognizer(
            supported_entity="STREET_ADDRESS",
            patterns=[_STREET_ADDRESS_PATTERN],
            supported_language="en",
        )
        self._analyzer.registry.add_recognizer(vin_recognizer)
        self._analyzer.registry.add_recognizer(street_recognizer)
        self._anonymizer = AnonymizerEngine()

    @property
    def is_loaded(self) -> bool:
        """Return True when Presidio analyzer and anonymizer are initialized."""
        return self._analyzer is not None and self._anonymizer is not None

    def _filter_results(
        self, text: str, results: list[RecognizerResult]
    ) -> list[RecognizerResult]:
        kept: list[RecognizerResult] = []
        for res in results:
            span = text[res.start : res.end]
            # Never allow-list emails, phone numbers, or 17-char VINs
            if res.entity_type in {"EMAIL_ADDRESS", "PHONE_NUMBER", "US_VIN"}:
                kept.append(res)
                continue
            if _is_allowlisted_span(span, res.entity_type):
                continue
            kept.append(res)
        return kept

    def scrub(self, text: str) -> tuple[str, int]:
        """Scrub PII from ``text`` and return ``(scrubbed_text, redaction_count)``."""
        if not text:
            return text, 0

        raw_results = self._analyzer.analyze(
            text=text,
            entities=_TARGET_ENTITIES,
            language="en",
            score_threshold=self.score_threshold,
        )
        filtered = self._filter_results(text, raw_results)
        if not filtered:
            return text, 0

        anonymized = self._anonymizer.anonymize(
            text=text,
            analyzer_results=filtered,
            operators=_OPERATORS,
        )
        # Count actual non-overlapping replacements applied by Presidio anonymizer
        redaction_count = len(anonymized.items)
        return anonymized.text, redaction_count
