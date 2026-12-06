"""Section 3.5: Conditional Smart Casing & 2-Stage PII Redaction.

Implements:
1. Conditional acronym-preserving smart casing applied ONLY when
   ``uppercase_alpha_ratio > 0.80`` (preserving automotive acronyms and IDs
   such as ``ABS``, ``ADAS``, ``P0301``, ``24V-031``).
2. Stage 1 — Deterministic regex redaction on ``CDESCR``:
   - Emails -> ``[REDACTED_EMAIL]``
   - Phone numbers -> ``[REDACTED_PHONE]``
   - 17-char full VINs -> ``[REDACTED_VIN]``
   - Street addresses / ZIP+4 -> ``[REDACTED_ADDRESS]``
   - SSN-like patterns -> ``[REDACTED_ID]``
3. Stage 2 — NER ``PERSON`` redaction -> ``[REDACTED_NAME]`` (Presidio / spaCy
   when installed, with a high-precision context-aware fallback; preserves
   states, highways, OEMs, and vehicle models).
4. Drops consumer ``city`` and ``dealer_tel`` from Gold/Qdrant-ready records.
5. Emits ``pii_redaction_report.json`` audit artifact and provides an
   independent zero-PII-leakage audit helper.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

NerBackend = Literal["auto", "presidio", "spacy", "heuristic", "none"]

# ---------------------------------------------------------------------------
# 1. Conditional Acronym-Preserving Smart Casing
# ---------------------------------------------------------------------------

AUTOMOTIVE_ACRONYMS: frozenset[str] = frozenset(
    {
        "ABS",
        "ACC",
        "ADAS",
        "AEB",
        "AWD",
        "BCM",
        "BEV",
        "CVT",
        "DCT",
        "DOT",
        "ECM",
        "ECU",
        "EPA",
        "EPB",
        "EPS",
        "ESC",
        "EV",
        "FMVSS",
        "FWD",
        "GPS",
        "HEV",
        "HVAC",
        "LED",
        "MPH",
        "NHTSA",
        "OBD",
        "OBDII",
        "ODI",
        "OEM",
        "OTA",
        "PCM",
        "PHEV",
        "PSI",
        "RPM",
        "RWD",
        "SRS",
        "SUV",
        "TCM",
        "TPMS",
        "TSB",
        "USA",
        "USB",
        "VIN",
        "4WD",
        "2WD",
    }
)

# Automotive IDs that must remain uppercase during smart casing
_AUTOMOTIVE_ID_RE = re.compile(
    r"^(?:"
    r"[PCBU][0-3][0-9A-F]{3}"                          # OBD-II DTC (e.g. P0301, P0A80)
    r"|\d{2}[VECT]-?\d{3}(?:\d{3})?"                   # NHTSA Recall ID (e.g. 24V-031, 24V031000)
    r"|(?:PE|EA|RQ|DP|AQ|SQ|EQ|ID|TA|RP)\d{2}-?\d{3}"  # NHTSA Investigation ID (e.g. PE24001)
    r"|\[REDACTED_[A-Z]+\]"                            # Redaction placeholders
    r"|OBD-II"
    r"|F-[1-5]50"
    r"|[CHB]R-V"
    r"|RAV4"
    r"|EV[69]"
    r")$"
)

_TOKEN_SPLIT_RE = re.compile(r"(\[REDACTED_[A-Z]+\]|[^\s]+|\s+)")
_SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]*$")


def uppercase_alpha_ratio(text: str | None) -> float:
    """Return the fraction of alphabetic characters in ``text`` that are uppercase."""
    if not text:
        return 0.0
    alpha_count = 0
    upper_count = 0
    for ch in text:
        if ch.isalpha():
            alpha_count += 1
            if ch.isupper():
                upper_count += 1
    if alpha_count == 0:
        return 0.0
    return upper_count / alpha_count


def _format_smart_token(token: str, *, sentence_start: bool) -> str:
    if token.isspace():
        return token

    # Preserve redaction placeholders verbatim
    if token.startswith("[REDACTED_") and token.endswith("]"):
        return token

    # Strip surrounding punctuation to inspect the core word/ID
    lead = ""
    trail = ""
    core = token
    while core and not core[0].isalnum() and core[0] != "[":
        lead += core[0]
        core = core[1:]
    while core and not core[-1].isalnum() and core[-1] != "]":
        trail = core[-1] + trail
        core = core[:-1]

    if not core:
        return token

    upper_core = core.upper()
    if upper_core in AUTOMOTIVE_ACRONYMS or _AUTOMOTIVE_ID_RE.match(upper_core):
        return f"{lead}{upper_core}{trail}"

    # Pronoun "I" / contractions like "I'M", "I'VE"
    if upper_core == "I" or upper_core.startswith("I'"):
        rest = core[1:].lower()
        return f"{lead}I{rest}{trail}"

    lower_core = core.lower()
    if sentence_start:
        lower_core = lower_core[0].upper() + lower_core[1:]
    return f"{lead}{lower_core}{trail}"


def smart_case(text: str | None, *, threshold: float = 0.80) -> tuple[str | None, bool]:
    """Apply acronym-preserving sentence casing ONLY when ``uppercase_alpha_ratio > threshold``."""
    if not text:
        return text, False
    if uppercase_alpha_ratio(text) <= threshold:
        return text, False

    tokens = _TOKEN_SPLIT_RE.findall(text)
    out: list[str] = []
    sentence_start = True
    for tok in tokens:
        if tok.isspace():
            out.append(tok)
            if "\n" in tok:
                sentence_start = True
            continue
        out.append(_format_smart_token(tok, sentence_start=sentence_start))
        sentence_start = bool(_SENTENCE_END_RE.search(tok))

    return "".join(out), True


# ---------------------------------------------------------------------------
# 2. Stage 1 — Deterministic Regex PII Redaction
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)

# 17-character VIN: valid ISO 3779 alphabet (excludes I, O, Q), must contain
# at least one letter and at least 4 digits to avoid matching 17-letter words.
_VIN_CANDIDATE_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")

_SSN_RE = re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")

_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\w)"
)

_STREET_ADDRESS_RE = re.compile(
    r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Za-z0-9'.-]+\s+){1,4}"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|"
    r"Court|Ct|Way|Parkway|Pkwy|Circle|Cir|Place|Pl|Trail|Trl|Terrace|Ter)\b\.?",
    re.IGNORECASE,
)

_ZIP_PLUS_4_RE = re.compile(r"\b\d{5}-\d{4}\b")


def _is_valid_vin_match(token: str) -> bool:
    has_letter = any(ch.isalpha() for ch in token)
    digit_count = sum(1 for ch in token if ch.isdigit())
    # Standard 17-char VINs have a 6-digit (or >=4 digit) serial + model-year digit
    return has_letter and digit_count >= 4


def redact_pii_stage1(text: str | None) -> tuple[str | None, dict[str, int]]:
    """Stage 1 deterministic regex PII redaction.

    Returns ``(redacted_text, entity_counts)``.
    """
    if not text:
        return text, {}

    counts: Counter[str] = Counter()
    result = text

    def _sub_count(pattern: re.Pattern[str], placeholder: str, label: str, s: str) -> str:
        n = 0

        def _repl(_m: re.Match[str]) -> str:
            nonlocal n
            n += 1
            return placeholder

        out = pattern.sub(_repl, s)
        if n:
            counts[label] += n
        return out

    # 1. Emails
    result = _sub_count(_EMAIL_RE, "[REDACTED_EMAIL]", "EMAIL", result)

    # 2. 17-char VINs (must run before phone/ID patterns)
    vin_hits = 0

    def _vin_repl(m: re.Match[str]) -> str:
        nonlocal vin_hits
        tok = m.group(0)
        if _is_valid_vin_match(tok):
            vin_hits += 1
            return "[REDACTED_VIN]"
        return tok

    result = _VIN_CANDIDATE_RE.sub(_vin_repl, result)
    if vin_hits:
        counts["VIN"] += vin_hits

    # 3. SSN-like IDs
    result = _sub_count(_SSN_RE, "[REDACTED_ID]", "ID", result)

    # 4. Phone numbers
    result = _sub_count(_PHONE_RE, "[REDACTED_PHONE]", "PHONE", result)

    # 5. Street addresses & ZIP+4
    result = _sub_count(_STREET_ADDRESS_RE, "[REDACTED_ADDRESS]", "ADDRESS", result)
    result = _sub_count(_ZIP_PLUS_4_RE, "[REDACTED_ADDRESS]", "ADDRESS", result)

    return result, dict(counts)


# ---------------------------------------------------------------------------
# 3. Stage 2 — NER PERSON Redaction (Presidio / spaCy / Context Fallback)
# ---------------------------------------------------------------------------

# Protected automotive, geographic, and regulatory terms that must NEVER be
# redacted as PERSON names.
AUTOMOTIVE_PROTECTED_TERMS: frozenset[str] = frozenset(
    {
        # OEMs & autonomous operators
        "TOYOTA",
        "HONDA",
        "FORD",
        "CHEVROLET",
        "CHEVY",
        "TESLA",
        "HYUNDAI",
        "KIA",
        "SUBARU",
        "WAYMO",
        "ZOOX",
        "CRUISE",
        "NHTSA",
        "DOT",
        "EPA",
        # Popular vehicle models that NER models sometimes confuse with person names
        "CAMRY",
        "COROLLA",
        "SIENNA",
        "TACOMA",
        "TUNDRA",
        "HIGHLANDER",
        "PRIUS",
        "CIVIC",
        "ACCORD",
        "ODYSSEY",
        "PILOT",
        "RIDGELINE",
        "BRONCO",
        "MUSTANG",
        "RANGER",
        "MAVERICK",
        "EXPLORER",
        "ESCAPE",
        "EXPEDITION",
        "BLAZER",
        "EQUINOX",
        "MALIBU",
        "SILVERADO",
        "SUBURBAN",
        "TAHOE",
        "TRAVERSE",
        "ELANTRA",
        "SONATA",
        "TUCSON",
        "PALISADE",
        "KONA",
        "SANTA",
        "SORENTO",
        "TELLURIDE",
        "SPORTAGE",
        "FORTE",
        "SOUL",
        "CARNIVAL",
        "OUTBACK",
        "FORESTER",
        "IMPREZA",
        "LEGACY",
        "ASCENT",
        "CROSSTREK",
        # US States (full names)
        "ALABAMA",
        "ALASKA",
        "ARIZONA",
        "ARKANSAS",
        "CALIFORNIA",
        "COLORADO",
        "CONNECTICUT",
        "DELAWARE",
        "FLORIDA",
        "GEORGIA",
        "HAWAII",
        "IDAHO",
        "ILLINOIS",
        "INDIANA",
        "IOWA",
        "KANSAS",
        "KENTUCKY",
        "LOUISIANA",
        "MAINE",
        "MARYLAND",
        "MASSACHUSETTS",
        "MICHIGAN",
        "MINNESOTA",
        "MISSISSIPPI",
        "MISSOURI",
        "MONTANA",
        "NEBRASKA",
        "NEVADA",
        "HAMPSHIRE",
        "JERSEY",
        "MEXICO",
        "YORK",
        "CAROLINA",
        "DAKOTA",
        "OHIO",
        "OKLAHOMA",
        "OREGON",
        "PENNSYLVANIA",
        "RHODE",
        "TENNESSEE",
        "TEXAS",
        "UTAH",
        "VERMONT",
        "VIRGINIA",
        "WASHINGTON",
        "WISCONSIN",
        "WYOMING",
        # Roads / Highways
        "INTERSTATE",
        "HIGHWAY",
        "ROUTE",
        "FREEWAY",
        "TURNPIKE",
        "PARKWAY",
        # Common false-positive nouns in capitalized complaint contexts
        "SERVICE",
        "DEALER",
        "DEALERSHIP",
        "MOTOR",
        "MOTORS",
        "COMPANY",
        "CENTER",
        "MANAGER",
        "ADVISOR",
        "TECHNICIAN",
        "MECHANIC",
        "SAFETY",
        "BRAKE",
        "BRAKES",
        "ENGINE",
        "TRANSMISSION",
        "AIRBAG",
        "BATTERY",
        "STEERING",
        "VEHICLE",
        "OWNER",
        "DRIVER",
        "PASSENGER",
        "POLICE",
        "COUNTY",
        "STATE",
    }
)

# High-precision contextual PERSON patterns used when Presidio/spaCy are unavailable
_HEURISTIC_PERSON_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Honorific + Name: "Mr. John Smith", "Dr. Jane Doe", "Ms. Maria Garcia"
    re.compile(
        r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+([A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20})?)\b"
    ),
    # Explicit self-introduction / contact cues
    re.compile(
        r"\b(?:my name is|name is|spoke with|talked to|contacted|contact|"
        r"service advisor|service manager|technician|signed by|driver)\s+"
        r"([A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20})\b",
        re.IGNORECASE,
    ),
)

_CACHED_BACKEND: str | None = None
_CACHED_ENGINE: Any = None


def _is_protected_entity(span_text: str) -> bool:
    words = [w.strip(".,;:!?()[]\"'").upper() for w in span_text.split() if w.strip()]
    if not words:
        return True
    if any(w in AUTOMOTIVE_PROTECTED_TERMS for w in words):
        return True
    if any(w.startswith("[REDACTED_") for w in words):
        return True
    return False


def resolve_ner_backend(preferred: NerBackend = "auto") -> tuple[str, Any]:
    """Resolve and cache the active Stage-2 NER backend."""
    global _CACHED_BACKEND, _CACHED_ENGINE
    if preferred == "none":
        return "none", None
    if preferred == "heuristic":
        return "heuristic", None
    if preferred == "auto" and _CACHED_BACKEND is not None:
        return _CACHED_BACKEND, _CACHED_ENGINE

    if preferred in {"auto", "presidio"}:
        try:
            from presidio_analyzer import AnalyzerEngine  # type: ignore[import-not-found]

            engine = AnalyzerEngine()
            if preferred == "auto":
                _CACHED_BACKEND, _CACHED_ENGINE = "presidio", engine
            return "presidio", engine
        except Exception:
            if preferred == "presidio":
                raise

    if preferred in {"auto", "spacy"}:
        try:
            import spacy  # type: ignore[import-not-found]

            nlp = spacy.load("en_core_web_sm")
            if preferred == "auto":
                _CACHED_BACKEND, _CACHED_ENGINE = "spacy", nlp
            return "spacy", nlp
        except Exception:
            if preferred == "spacy":
                raise

    if preferred == "auto":
        _CACHED_BACKEND, _CACHED_ENGINE = "heuristic", None
    return "heuristic", None


def _apply_span_replacements(text: str, spans: list[tuple[int, int]]) -> tuple[str, int]:
    """Replace non-overlapping character spans with ``[REDACTED_NAME]``."""
    if not spans:
        return text, 0
    # Sort descending by start so replacements don't shift earlier offsets
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    out = text
    for start, end in reversed(merged):
        out = out[:start] + "[REDACTED_NAME]" + out[end:]
    return out, len(merged)


def redact_pii_stage2(
    text: str | None, *, ner_backend: NerBackend = "auto"
) -> tuple[str | None, int, str]:
    """Stage 2 NER ``PERSON`` redaction preserving OEMs, models, states & highways.

    Returns ``(redacted_text, person_count, backend_used)``.
    """
    if not text:
        return text, 0, "none"

    backend, engine = resolve_ner_backend(ner_backend)
    if backend == "none":
        return text, 0, "none"

    spans: list[tuple[int, int]] = []
    if backend == "presidio":
        results = engine.analyze(text=text, entities=["PERSON"], language="en")
        for res in results:
            snippet = text[res.start : res.end]
            if not _is_protected_entity(snippet):
                spans.append((res.start, res.end))
    elif backend == "spacy":
        doc = engine(text)
        for ent in doc.ents:
            if ent.label_ == "PERSON" and not _is_protected_entity(ent.text):
                spans.append((ent.start_char, ent.end_char))
    else:
        for pat in _HEURISTIC_PERSON_PATTERNS:
            for match in pat.finditer(text):
                name_text = match.group(1)
                # Ensure the captured name is actually capitalized (Title Case)
                if not all(w[0].isupper() for w in name_text.split() if w):
                    continue
                if not _is_protected_entity(name_text):
                    spans.append((match.start(1), match.end(1)))

    redacted, count = _apply_span_replacements(text, spans)
    return redacted, count, backend


# ---------------------------------------------------------------------------
# 4. Combined Pipeline, Gold Field Scrubbing & Audit Artifact
# ---------------------------------------------------------------------------

CONSUMER_PII_FIELDS_TO_DROP: frozenset[str] = frozenset(
    {"city", "CITY", "dealer_tel", "DEALER_TEL"}
)


@dataclass
class PiiRedactionReport:
    """Audit artifact serialized to ``pii_redaction_report.json`` per Section 3.5."""

    total_narratives_scanned: int = 0
    narratives_with_redactions: int = 0
    smart_cased_count: int = 0
    ner_backend_used: str = "heuristic"
    counts_by_entity: dict[str, int] = field(default_factory=dict)
    redacted_samples: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_narratives_scanned": self.total_narratives_scanned,
            "narratives_with_redactions": self.narratives_with_redactions,
            "smart_cased_count": self.smart_cased_count,
            "ner_backend_used": self.ner_backend_used,
            "counts_by_entity": dict(sorted(self.counts_by_entity.items())),
            "redacted_samples": self.redacted_samples,
        }


def clean_and_redact_text(
    text: str | None,
    *,
    apply_smart_casing: bool = True,
    apply_pii_redaction: bool = True,
    ner_backend: NerBackend = "auto",
) -> tuple[str | None, dict[str, int], bool, str]:
    """Run Section 3.5 pipeline on a single narrative string.

    Order:
    1. Stage 1 regex redaction (so VINs/emails/phones are replaced before casing)
    2. Conditional smart casing (only if ``uppercase_alpha_ratio > 0.80``)
    3. Stage 2 NER ``PERSON`` redaction (benefits from clean sentence casing)
    """
    if not text:
        return text, {}, False, "none"

    entity_counts: Counter[str] = Counter()
    current: str | None = text
    was_smart_cased = False
    backend_used = "none"

    if apply_pii_redaction:
        current, stage1_counts = redact_pii_stage1(current)
        entity_counts.update(stage1_counts)

    if apply_smart_casing:
        current, was_smart_cased = smart_case(current)

    if apply_pii_redaction:
        current, person_count, backend_used = redact_pii_stage2(
            current, ner_backend=ner_backend
        )
        if person_count:
            entity_counts["PERSON"] += person_count

    return current, dict(entity_counts), was_smart_cased, backend_used


def clean_complaint_records(
    records: Iterable[dict[str, Any]],
    *,
    ner_backend: NerBackend = "auto",
    max_audit_samples: int = 20,
) -> tuple[list[dict[str, Any]], PiiRedactionReport]:
    """Apply Section 3.5 smart casing, 2-stage PII redaction, and drop consumer PII columns."""
    report = PiiRedactionReport()
    total_counts: Counter[str] = Counter()
    cleaned: list[dict[str, Any]] = []

    for rec in records:
        out = {
            k: v for k, v in rec.items() if k not in CONSUMER_PII_FIELDS_TO_DROP
        }
        raw_text = out.get("cdescr")
        if raw_text:
            report.total_narratives_scanned += 1
            redacted, counts, was_cased, backend = clean_and_redact_text(
                raw_text,
                apply_smart_casing=True,
                apply_pii_redaction=True,
                ner_backend=ner_backend,
            )
            out["cdescr"] = redacted
            if backend != "none":
                report.ner_backend_used = backend
            if was_cased:
                report.smart_cased_count += 1
            if counts:
                report.narratives_with_redactions += 1
                total_counts.update(counts)
                if len(report.redacted_samples) < max_audit_samples:
                    report.redacted_samples.append(
                        {
                            "odino": out.get("odino"),
                            "entities_found": counts,
                            "redacted_excerpt": (redacted or "")[:240],
                        }
                    )
        cleaned.append(out)

    report.counts_by_entity = dict(total_counts)
    return cleaned, report


def emit_pii_redaction_report(
    report: PiiRedactionReport, output_path: Path | str
) -> Path:
    """Write ``pii_redaction_report.json`` audit artifact to disk."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return out


def audit_zero_pii_leakage(texts: Iterable[str | None]) -> dict[str, int]:
    """Independent regex audit verifying 0 raw emails, phones, or 17-char VINs remain."""
    leaks: Counter[str] = Counter()
    for text in texts:
        if not text:
            continue
        emails = _EMAIL_RE.findall(text)
        if emails:
            leaks["EMAIL"] += len(emails)
        phones = _PHONE_RE.findall(text)
        if phones:
            leaks["PHONE"] += len(phones)
        vins = [m.group(0) for m in _VIN_CANDIDATE_RE.finditer(text) if _is_valid_vin_match(m.group(0))]
        if vins:
            leaks["VIN"] += len(vins)
    return dict(leaks)
