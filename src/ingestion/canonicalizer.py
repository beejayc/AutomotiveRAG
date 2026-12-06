"""Section 3.3: Canonical Entity Resolution (Shared by Qdrant, Graph & Runtime vPIC).

All 7 sources — NHTSA Recalls, Complaints, TSBs, Investigations, OBDex DTCs,
EPA Vehicle Specs, and runtime vPIC VIN Decoder responses — pass through this
single deterministic canonicalizer so IDs align 1-to-1 across vector retrieval,
graph traversal, and live VIN lookups.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# ---------------------------------------------------------------------------
# 1. Make / OEM Normalization
# ---------------------------------------------------------------------------

OEM_ALIAS_MAP: dict[str, str] = {
    # FORD
    "FORD": "FORD",
    "FORD MOTOR COMPANY": "FORD",
    "FORD MOTOR CO": "FORD",
    "FORD MOTOR CO.": "FORD",
    "FORD (FORD MOTOR COMPANY)": "FORD",
    # TOYOTA
    "TOYOTA": "TOYOTA",
    "TOYOTA MOTOR CORPORATION": "TOYOTA",
    "TOYOTA MOTOR NORTH AMERICA": "TOYOTA",
    "TOYOTA MOTOR SALES": "TOYOTA",
    "TOYOTA MOTOR SALES, U.S.A., INC.": "TOYOTA",
    "TOYOTA MOTOR ENGINEERING & MANUFACTURING": "TOYOTA",
    # HONDA
    "HONDA": "HONDA",
    "HONDA (AMERICAN HONDA MOTOR CO.)": "HONDA",
    "AMERICAN HONDA MOTOR CO.": "HONDA",
    "AMERICAN HONDA MOTOR CO": "HONDA",
    "HONDA MOTOR CO.": "HONDA",
    "HONDA MOTOR COMPANY": "HONDA",
    # CHEVROLET
    "CHEVROLET": "CHEVROLET",
    "CHEVY": "CHEVROLET",
    "CHEVROLET MOTOR DIVISION": "CHEVROLET",
    # TESLA
    "TESLA": "TESLA",
    "TESLA, INC.": "TESLA",
    "TESLA INC": "TESLA",
    "TESLA INC.": "TESLA",
    "TESLA MOTORS": "TESLA",
    "TESLA MOTORS, INC.": "TESLA",
    # HYUNDAI
    "HYUNDAI": "HYUNDAI",
    "HYUNDAI MOTOR AMERICA": "HYUNDAI",
    "HYUNDAI MOTOR COMPANY": "HYUNDAI",
    "HYUNDAI MOTOR CO": "HYUNDAI",
    "HYUNDAI MOTOR CO.": "HYUNDAI",
    "HYUNDAI-KIA AMERICA TECHNICAL CENTER INC": "HYUNDAI",
    # KIA
    "KIA": "KIA",
    "KIA MOTOR": "KIA",
    "KIA MOTORS": "KIA",
    "KIA MOTORS AMERICA": "KIA",
    "KIA MOTORS CORPORATION": "KIA",
    "KIA AMERICA, INC.": "KIA",
    "KIA AMERICA": "KIA",
    # SUBARU
    "SUBARU": "SUBARU",
    "SUBARU OF AMERICA, INC.": "SUBARU",
    "SUBARU OF AMERICA": "SUBARU",
    "SUBARU CORPORATION": "SUBARU",
    "FUJI HEAVY INDUSTRIES": "SUBARU",
}

_WHITESPACE_RE = re.compile(r"\s+")
_SLUG_RE = re.compile(r"[^A-Z0-9]+")


def canonicalize_make(raw_make: str | None) -> str | None:
    """Normalize raw Make / OEM string to canonical uppercase OEM name."""
    if not raw_make:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", raw_make.strip().upper())
    if not cleaned:
        return None
    if cleaned in OEM_ALIAS_MAP:
        return OEM_ALIAS_MAP[cleaned]

    # Strip trailing parenthetical corporate qualifiers, e.g. "HONDA (AMERICAN HONDA ...)"
    paren_base = cleaned.split("(", 1)[0].strip()
    if paren_base in OEM_ALIAS_MAP:
        return OEM_ALIAS_MAP[paren_base]

    # Strip common corporate suffixes if prefix matches a known canonical OEM
    for canonical in ("TOYOTA", "HONDA", "FORD", "CHEVROLET", "TESLA", "HYUNDAI", "KIA", "SUBARU"):
        if cleaned.startswith(f"{canonical} "):
            return canonical

    return cleaned


# ---------------------------------------------------------------------------
# 2. Model & Vehicle Key Normalization (NHTSA + EPA + Runtime vPIC)
# ---------------------------------------------------------------------------

# EPA baseModels that share a baseModel name between ICE and EV variants
EV_GUARDED_BASE_MODELS: frozenset[str] = frozenset(
    {"BLAZER", "EQUINOX", "SILVERADO"}
)

# Deterministic punctuation/spacing model canonicalization patterns
_MODEL_REGEX_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # Ford F-Series: F150 / F 150 -> F-150 (also F-250, F-350, F-450, F-550)
    (re.compile(r"\bF[\s-]?([1-5]50)\b"), r"F-\1"),
    # Honda CR-V / HR-V / BR-V
    (re.compile(r"\b([CHB]R)[\s-]?V\b"), r"\1-V"),
    # Toyota RAV4 / C-HR
    (re.compile(r"\bRAV[\s-]+4\b"), "RAV4"),
    (re.compile(r"\bC[\s-]?HR\b"), "C-HR"),
    # Tesla Model 3 / Y / S / X
    (re.compile(r"\bMODEL([3YSX])\b"), r"MODEL \1"),
    # Hyundai IONIQ 5 / 6
    (re.compile(r"\bIONIQ[\s-]?([56])\b"), r"IONIQ \1"),
    # Kia EV6 / EV9
    (re.compile(r"\bEV[\s-]+([69])\b"), r"EV\1"),
    # Ford Mustang Mach-E
    (re.compile(r"\bMACH[\s-]+E\b"), "MACH-E"),
    # Hyundai Santa Fe / Santa Cruz
    (re.compile(r"\bSANTAFE\b"), "SANTA FE"),
    (re.compile(r"\bSANTACRUZ\b"), "SANTA CRUZ"),
    # Subaru Crosstrek / XV Crosstrek
    (re.compile(r"\bXV[\s-]+CROSSTREK\b"), "CROSSTREK"),
)

# Fatal vPIC ErrorCodes that indicate an undecodable VIN (per §2.1 & §6)
VPIC_FATAL_ERROR_CODES: frozenset[str] = frozenset({"7", "8", "11", "400"})


def _normalize_model_tokens(raw: str) -> str:
    text = raw.strip().upper()
    # Normalize slashes/underscores to spaces; keep hyphens for regex rules
    text = text.replace("_", " ")
    text = _WHITESPACE_RE.sub(" ", text)
    for pattern, replacement in _MODEL_REGEX_RULES:
        text = pattern.sub(replacement, text)
    text = _WHITESPACE_RE.sub(" ", text).strip(" -/")
    return text


def canonicalize_model(
    raw_model: str | None,
    *,
    make: str | None = None,
    series: str | None = None,
    base_model: str | None = None,
    atv_type: str | None = None,
) -> str | None:
    """Normalize vehicle model across NHTSA, EPA, and runtime vPIC inputs.

    - When ``base_model`` (EPA) is provided, uses ``base_model`` as the primary
      canonical root and applies the EV-variant guard (``atv_type == 'EV'`` for
      ``BLAZER EV`` / ``EQUINOX EV`` / ``SILVERADO EV``, or when raw ``model``
      explicitly contains ``EV`` while ``base_model`` omits it).
    - When ``series`` (vPIC) is provided (e.g. ``Model='Silverado'``,
      ``Series='1500'``), merges ``Series`` into ``Model`` when not already
      present (producing ``SILVERADO 1500``).
    """
    _ = make  # Reserved for future make-scoped disambiguation
    source_text = (base_model or "").strip() or (raw_model or "").strip()
    if not source_text:
        return None

    normalized = _normalize_model_tokens(source_text)

    # vPIC (Model + Series) merge
    if series:
        series_norm = _normalize_model_tokens(series)
        if series_norm and series_norm not in normalized.split():
            # Avoid duplicating if series_norm is already a substring token
            if not re.search(rf"\b{re.escape(series_norm)}\b", normalized):
                normalized = f"{normalized} {series_norm}"

    # EPA EV-variant guard (atvType == "EV")
    if atv_type and atv_type.strip().upper() == "EV":
        has_ev_token = bool(re.search(r"\bE?UV\b|\bEV\b|\bEV\d+\b", normalized))
        raw_has_ev = bool(raw_model and re.search(r"\bEV\b", raw_model.upper()))
        if not has_ev_token and (normalized in EV_GUARDED_BASE_MODELS or raw_has_ev):
            normalized = f"{normalized} EV"

    return normalized or None


def build_vehicle_key(make: str, model: str, year: int) -> str:
    """Build canonical ``'{MAKE}|{MODEL}|{YEAR}'`` key."""
    return f"{make}|{model}|{year}"


@dataclass(frozen=True)
class CanonicalVehicle:
    """Canonicalized vehicle identity shared by Qdrant, Neo4j, and vPIC."""

    make: str
    model: str
    year: int
    vehicle_key: str


def canonicalize_vehicle(
    raw_make: str | None,
    raw_model: str | None,
    year: int | str | None,
    *,
    series: str | None = None,
    base_model: str | None = None,
    atv_type: str | None = None,
) -> CanonicalVehicle | None:
    """Canonicalize ``(make, model, year)`` into a :class:`CanonicalVehicle`."""
    make = canonicalize_make(raw_make)
    model = canonicalize_model(
        raw_model,
        make=make,
        series=series,
        base_model=base_model,
        atv_type=atv_type,
    )
    if not make or not model or year is None:
        return None
    try:
        year_int = int(str(year).strip())
    except ValueError:
        return None
    if year_int == 9999 or year_int < 1900 or year_int > 2100:
        return None
    return CanonicalVehicle(
        make=make,
        model=model,
        year=year_int,
        vehicle_key=build_vehicle_key(make, model, year_int),
    )


def canonicalize_vpic_record(vpic_row: dict[str, Any]) -> CanonicalVehicle | None:
    """Canonicalize a runtime vPIC ``DecodeVinValues`` result dictionary.

    - Parses comma-separated ``ErrorCode`` (rejects fatal codes like ``7``/``400``,
      allows ``0``, ``6`` for 11-char NHTSA VIN prefixes, and non-fatal ``1``).
    - Coerces ``""`` to ``None``.
    - Routes ``(Make, Model, Series, ModelYear)`` through the shared canonicalizer.
    """
    error_raw = str(vpic_row.get("ErrorCode") or "").strip()
    if error_raw:
        codes = {c.strip() for c in error_raw.split(",") if c.strip()}
        if codes & VPIC_FATAL_ERROR_CODES:
            return None

    make_raw = (vpic_row.get("Make") or "").strip() or None
    model_raw = (vpic_row.get("Model") or "").strip() or None
    series_raw = (vpic_row.get("Series") or "").strip() or None
    year_raw = (vpic_row.get("ModelYear") or "").strip() or None
    if not (make_raw and model_raw and year_raw):
        return None

    return canonicalize_vehicle(
        make_raw,
        model_raw,
        year_raw,
        series=series_raw,
    )


# ---------------------------------------------------------------------------
# 3. Component Hierarchy Normalization
# ---------------------------------------------------------------------------

UNKNOWN_COMPONENT_LABELS: frozenset[str] = frozenset(
    {"UNKNOWN OR OTHER", "UNKNOWN", "OTHER", "OTHER/UNKNOWN"}
)


@dataclass(frozen=True)
class CanonicalComponent:
    """Canonical 1–5 level NHTSA component representation."""

    raw: str
    l1: str
    l2: str | None
    levels: tuple[str, ...]
    name_canonical: str
    component_id: str
    is_unknown: bool


def _slugify_component_level(label: str) -> str:
    return _SLUG_RE.sub("_", label.upper()).strip("_")


def canonicalize_component(raw_component: str | None) -> CanonicalComponent | None:
    """Parse a colon-delimited NHTSA component string into canonical hierarchy.

    - Trims whitespace around ``:``, supports 1–5 levels (``l1`` always populated;
      ``l2`` nullable).
    - ``component_id = slug(l1)`` if ``l2`` is ``None``, else ``slug(l1)__slug(l2)``.
    - Flags ``UNKNOWN OR OTHER`` via ``is_unknown=True`` to exclude noisy hubs.
    """
    if not raw_component:
        return None
    parts = [
        _WHITESPACE_RE.sub(" ", seg.strip().upper())
        for seg in raw_component.split(":")
        if seg.strip()
    ]
    if not parts:
        return None

    levels = tuple(parts[:5])
    l1 = levels[0]
    l2 = levels[1] if len(levels) >= 2 else None

    l1_slug = _slugify_component_level(l1)
    if l2 is not None:
        l2_slug = _slugify_component_level(l2)
        component_id = f"{l1_slug}__{l2_slug}"
        name_canonical = f"{l1}: {l2}"
    else:
        component_id = l1_slug
        name_canonical = l1

    is_unknown = l1 in UNKNOWN_COMPONENT_LABELS
    return CanonicalComponent(
        raw=raw_component.strip(),
        l1=l1,
        l2=l2,
        levels=levels,
        name_canonical=name_canonical,
        component_id=component_id,
        is_unknown=is_unknown,
    )


# ---------------------------------------------------------------------------
# 4. Campaign ID Normalization (6-char FLAT_INV <-> 9-char FLAT_RCL)
# ---------------------------------------------------------------------------

_CAMPAIGN_RE = re.compile(r"^(\d{2})([VECT])-?(\d{3})(\d{3})?$")


@dataclass(frozen=True)
class CanonicalCampaignId:
    """Canonical recall campaign ID pair fixing 6-char vs 9-char INV->RCL joins."""

    campaign_id: str    # e.g. "24V-031"
    campaign_id_9: str  # e.g. "24V031000"


def canonicalize_campaign_id(raw_campno: str | None) -> CanonicalCampaignId | None:
    """Normalize 6-char (``24V031``), 9-char (``24V031000``), or hyphenated
    (``24V-031``) NHTSA recall campaign numbers to canonical ``24V-031`` and
    ``24V031000``.
    """
    if not raw_campno:
        return None
    cleaned = raw_campno.strip().upper()
    if not cleaned:
        return None
    match = _CAMPAIGN_RE.match(cleaned)
    if not match:
        return None
    yy, rtype, num, suffix = match.groups()
    suffix_3 = suffix if suffix is not None else "000"
    return CanonicalCampaignId(
        campaign_id=f"{yy}{rtype}-{num}",
        campaign_id_9=f"{yy}{rtype}{num}{suffix_3}",
    )


# ---------------------------------------------------------------------------
# 5. Investigation Derived Fields
# ---------------------------------------------------------------------------

VALID_INV_TYPES: frozenset[str] = frozenset(
    {"PE", "EA", "RQ", "DP", "AQ", "SQ", "EQ", "ID", "C", "TA", "RP"}
)
_INV_PREFIX_RE = re.compile(r"^([A-Z]+)")


@dataclass(frozen=True)
class InvestigationMeta:
    """Derived NHTSA Investigation metadata per Section 3.3."""

    action_number: str
    inv_type: str
    status: str  # "OPEN" | "CLOSED"


def derive_investigation_fields(
    action_number: str | None, cdate: str | None
) -> InvestigationMeta | None:
    """Derive ``inv_type`` from ``NHTSA ACTION NUMBER`` prefix and ``status`` from ``CDATE``."""
    if not action_number:
        return None
    act = action_number.strip().upper()
    if not act:
        return None

    match = _INV_PREFIX_RE.match(act)
    prefix = match.group(1) if match else "UNKNOWN"
    inv_type = prefix if prefix in VALID_INV_TYPES else "UNKNOWN"

    cdate_clean = (cdate or "").strip()
    status = "OPEN" if not cdate_clean else "CLOSED"
    return InvestigationMeta(action_number=act, inv_type=inv_type, status=status)


# ---------------------------------------------------------------------------
# 6. DTC Taxonomy (Deterministic SAE J2012 Derivation)
# ---------------------------------------------------------------------------

_DTC_RE = re.compile(r"^([PCBU])([0-3])([0-9A-F])([0-9A-F]{2})$")

_DTC_SYSTEM_MAP: dict[str, str] = {
    "P": "Powertrain",
    "C": "Chassis",
    "B": "Body",
    "U": "Network",
}

_DTC_P_SUBSYSTEM_MAP: dict[str, str] = {
    "0": "Fuel-Air-Aux",
    "1": "Fuel-Air",
    "2": "Fuel-Air",
    "3": "Ignition-Misfire",
    "4": "Emissions",
    "5": "Speed-Idle",
    "6": "Computer",
    "7": "Transmission",
    "8": "Transmission",
    "9": "Transmission",
    "A": "Hybrid-EV",
    "B": "Hybrid-EV",
    "C": "Hybrid-EV",
}


@dataclass(frozen=True)
class DtcTaxonomy:
    """Deterministic SAE J2012 taxonomy derived from a 5-character DTC code."""

    code: str
    system: str
    scope: str
    subsystem: str


def derive_dtc_taxonomy(raw_code: str | None) -> DtcTaxonomy | None:
    """Derive ``system``, ``scope``, and ``subsystem`` deterministically from a DTC code.

    Example: ``P0301`` -> ``Powertrain / Generic / Ignition-Misfire``.
    """
    if not raw_code:
        return None
    code = raw_code.strip().upper()
    match = _DTC_RE.match(code)
    if not match:
        return None

    c1, c2, c3, _rest = match.groups()
    system = _DTC_SYSTEM_MAP[c1]
    scope = "OEM" if c2 == "1" else "Generic"

    if c1 == "P" and c2 in {"0", "2"}:
        subsystem = _DTC_P_SUBSYSTEM_MAP.get(c3, "Powertrain-Other")
    elif c1 == "P":
        subsystem = "Powertrain-Extended"
    elif c1 == "C":
        subsystem = "Chassis-Brakes-Steering"
    elif c1 == "B":
        subsystem = "Body-Interior-Safety"
    else:
        subsystem = "Network-Communication"

    return DtcTaxonomy(
        code=code,
        system=system,
        scope=scope,
        subsystem=subsystem,
    )
