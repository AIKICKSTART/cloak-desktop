"""Regional regex layer — curated subset of the CLOAK pii_patterns pack.

Provides high-confidence detections for government / financial identifiers
that Presidio's built-in NER is unreliable at catching (regional tax numbers,
business registration numbers, national health IDs, bank codes, etc.).

Each pattern is already compiled in ``pii_patterns``; we map the pattern name
to our business-facing entity type and emit :class:`Detection` records at
offsets within the input text.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from app.services.checksum import (
    CheckResult,
    check_abn,
    check_acn,
    check_luhn,
    check_medicare,
    check_nz_ird,
    check_tfn,
)
from app.services.pii_patterns import (
    AU_PATTERNS,
    CA_PATTERNS,
    COMMON_PATTERNS,
    NZ_PATTERNS,
    UK_PATTERNS,
    US_PATTERNS,
)

# DET-09 — L1.5 checksum wiring. Pattern name → check function.
# For each L1 hit whose pattern has a public check-digit algorithm, apply
# the check and multiply the confidence by ``CheckResult.multiplier``.
#   Result.VALID          → multiplier 1.0   (score unchanged)
#   Result.NOT_APPLICABLE → multiplier 1.0   (score unchanged; wrong length)
#   Result.INVALID        → multiplier 0.37  (0.95 → 0.35, below Presidio 0.4 floor)
# Patterns without a public algorithm (driver's licence, passport, phone,
# postcode, UTR, EIN, ITIN) are intentionally absent — context-word boosting
# in the regex itself is their integrity signal.
_CHECKS: dict[str, Callable[[str], CheckResult]] = {
    "AU_TFN": check_tfn,
    "AU_ABN": check_abn,
    "AU_ACN": check_acn,
    "AU_MEDICARE": check_medicare,
    "NZ_IRD": check_nz_ird,
    "CA_SIN": check_luhn,  # 9-digit Luhn per ISO/IEC 7812.
}

# Curated pattern → (entity_type, score) mapping.
# Excludes patterns Presidio already covers (EMAIL, CREDIT_CARD, US_SSN, US_PHONE)
# and excludes "__FIELD" / "__JSON" / "__CTX" variants which are only useful
# when paired with their primary pattern.
_REGIONAL_PATTERNS: list[tuple[str, re.Pattern[str], str, float]] = [
    # ---- Australia ----
    ("AU_TFN", AU_PATTERNS["AU_TFN"], "tax_id", 0.95),
    ("AU_ABN", AU_PATTERNS["AU_ABN"], "business_id", 0.9),
    ("AU_ACN", AU_PATTERNS["AU_ACN"], "business_id", 0.9),
    ("AU_MEDICARE", AU_PATTERNS["AU_MEDICARE"], "health_id", 0.9),
    # Context-anchored Medicare (keyword prefix) — higher confidence than bare number.
    ("AU_MEDICARE__CTX", AU_PATTERNS["AU_MEDICARE__CTX"], "health_id", 0.95),
    ("AU_DRIVERS_LICENSE", AU_PATTERNS["AU_DRIVERS_LICENSE"], "identifier", 0.85),
    ("AU_PASSPORT", AU_PATTERNS["AU_PASSPORT"], "identifier", 0.9),
    # Centrelink Reference Number — government benefits ID, not covered by Presidio.
    ("AU_CRN", AU_PATTERNS["AU_CRN"], "identifier", 0.9),
    ("AU_MOBILE", AU_PATTERNS["AU_MOBILE"], "phone", 0.9),
    ("AU_PHONE", AU_PATTERNS["AU_PHONE"], "phone", 0.85),
    ("AU_FREECALL", AU_PATTERNS["AU_FREECALL"], "phone", 0.85),
    # Australian bank routing code (BSB NNN-NNN) — context-anchored.
    # Not covered by Presidio. Critical for financial documents.
    ("BSB", AU_PATTERNS["BSB"], "account", 0.9),
    # Bank account numbers (context-anchored, 5-18 digits).
    # Primary pattern + JSON + field-label variants.
    ("BANK_ACCOUNT", AU_PATTERNS["BANK_ACCOUNT"], "account", 0.85),
    ("BANK_ACCOUNT__JSON", AU_PATTERNS["BANK_ACCOUNT__JSON"], "account", 0.9),
    ("BANK_ACCOUNT__FIELD", AU_PATTERNS["BANK_ACCOUNT__FIELD"], "account", 0.9),
    # ---- Date of Birth (cross-region) ----
    # Not reliably caught by Presidio's spaCy NER. These patterns are
    # context-anchored to DOB/birth keywords so FP rate is low.
    ("DATE_OF_BIRTH", COMMON_PATTERNS["DATE_OF_BIRTH"], "date_of_birth", 0.9),
    ("DATE_OF_BIRTH__ISO", COMMON_PATTERNS["DATE_OF_BIRTH__ISO"], "date_of_birth", 0.95),
    ("DATE_OF_BIRTH__FIELD", COMMON_PATTERNS["DATE_OF_BIRTH__FIELD"], "date_of_birth", 0.95),
    ("DATE_OF_BIRTH__EXTENDED", COMMON_PATTERNS["DATE_OF_BIRTH__EXTENDED"], "date_of_birth", 0.85),
    ("DATE_OF_BIRTH__REVERSE", COMMON_PATTERNS["DATE_OF_BIRTH__REVERSE"], "date_of_birth", 0.85),
    # ---- Person Name (field-label anchored, cross-region) ----
    # Presidio catches free-text names via spaCy NER; these patterns catch
    # explicitly labelled names ("Full Name:", "Patient Name:", "Dear Mr.").
    # Score is intentionally modest (0.75) to avoid FP on role titles without names.
    ("PERSON_NAME__FIELD", COMMON_PATTERNS["PERSON_NAME__FIELD"], "person", 0.8),
    ("PERSON_NAME__SALUTATION", COMMON_PATTERNS["PERSON_NAME__SALUTATION"], "person", 0.75),
    # ---- Phone (cross-region / international) ----
    # AU_MOBILE / AU_PHONE cover AU-formatted numbers.
    # PHONE__INTL catches +CC international numbers not covered by AU_MOBILE.
    # PHONE__CONTEXT catches numbers near phone/contact keywords.
    # Excluded: US_PHONE__CROSS (already in Presidio for US SSN co-occurrence).
    ("PHONE__INTL", COMMON_PATTERNS["PHONE__INTL"], "phone", 0.85),
    ("PHONE__CONTEXT", COMMON_PATTERNS["PHONE__CONTEXT"], "phone", 0.8),
    # ---- Claims / Reference Numbers (cross-region) ----
    ("CLAIM_NUMBER", COMMON_PATTERNS["CLAIM_NUMBER"], "identifier", 0.85),
    ("CLAIM_NUMBER__CTX", COMMON_PATTERNS["CLAIM_NUMBER__CTX"], "identifier", 0.8),
    # ---- United Kingdom ----
    ("UK_NINO", UK_PATTERNS["UK_NINO"], "tax_id", 0.95),
    ("UK_NHS", UK_PATTERNS["UK_NHS"], "health_id", 0.95),
    ("UK_UTR", UK_PATTERNS["UK_UTR"], "tax_id", 0.9),
    ("UK_COMPANIES_HOUSE", UK_PATTERNS["UK_COMPANIES_HOUSE"], "business_id", 0.9),
    ("UK_VAT", UK_PATTERNS["UK_VAT"], "business_id", 0.9),
    ("UK_POSTCODE", UK_PATTERNS["UK_POSTCODE"], "address", 0.8),
    ("UK_DRIVERS_LICENSE", UK_PATTERNS["UK_DRIVERS_LICENSE"], "identifier", 0.85),
    # ---- United States ----
    # Presidio's built-in US_SSN requires context words. Adding the strict
    # 3-2-4 digit pattern here so bare SSN strings in isolated form fields
    # (opaque AcroForm names without surrounding text) still get caught.
    ("US_SSN_STRICT", US_PATTERNS["US_SSN"], "tax_id", 0.85),
    ("US_EIN", US_PATTERNS["US_EIN"], "business_id", 0.9),
    ("US_ITIN", US_PATTERNS["US_ITIN"], "tax_id", 0.9),
    ("US_DRIVERS_LICENSE", US_PATTERNS["US_DRIVERS_LICENSE"], "identifier", 0.8),
    ("US_ZIP", US_PATTERNS["US_ZIP"], "address", 0.6),
    # ---- Canada ----
    *(
        [("CA_SIN", CA_PATTERNS["CA_SIN"], "tax_id", 0.95)]
        if "CA_SIN" in CA_PATTERNS
        else []
    ),
    # ---- New Zealand ----
    *(
        [("NZ_IRD", NZ_PATTERNS["NZ_IRD"], "tax_id", 0.95)]
        if "NZ_IRD" in NZ_PATTERNS
        else []
    ),
    # ---- Calculation-critical values (RETAIN policy — pass through unchanged) ----
    # These are detected so they appear in the ledger and Pipeline Status,
    # but the replacer skips placeholder minting for them. Reasoning on the
    # AI-ready equivalent must see the real numbers.
    (
        "CURRENCY_AMOUNT",
        re.compile(
            r"(?:(?:A|US|NZ|CA)?\$|£|€|¥|AUD|USD|GBP|EUR|NZD|CAD)\s?"
            r"\d{1,3}(?:,\d{3})*(?:\.\d{2})?"
        ),
        "currency_amount",
        0.95,
    ),
    (
        "PERCENTAGE",
        re.compile(r"\b\d+(?:\.\d+)?\s?%(?:\s?(?:APR|p\.a\.?))?"),
        "percentage",
        0.95,
    ),
    # ---- Generic enterprise identifiers ----
    # Matches multi-part hyphenated identifiers with at least two uppercase
    # segments and at least one numeric character. Catches patterns like
    # RTA-NSW-00812-2026, MTR-GRAN-2026-0047, CLM-AU-00218-2026,
    # APP-US-7801-26, EMP-LWS-04471, POL-NWM-4471-22X — the sort of
    # reference codes every enterprise document carries.
    # The leading lookahead requires ≥1 digit somewhere in the ID body so
    # ALL-CAPS hyphenated phrases like TAX-FREE, SKIP-LEVEL, CARRY-OVER,
    # FIRST-AIDER, RIGHT-TO-WORK are rejected — they look like identifiers
    # but are English compound words.
    (
        "ENTERPRISE_ID",
        re.compile(
            r"\b"
            r"(?:[A-Z]{2,6}-){1,3}"          # 1–3 leading uppercase chunks
            r"(?:[A-Z]{1,6}-)?"               # optional extra chunk
            r"(?=[A-Z0-9-]*\d)"               # require ≥1 digit in the tail
            r"[A-Z0-9]{2,8}(?:-[A-Z0-9]{2,8})*"  # id body
        ),
        "identifier",
        0.85,
    ),
    # Licence / cert numbers with region + digits (e.g. NSW 27 415 884, CA D4418776).
    (
        "REGION_LICENCE",
        re.compile(
            r"\b(?:NSW|VIC|QLD|WA|SA|TAS|ACT|NT|CA|NY|TX|FL|OR)"
            r"\s+[A-Z]?\d{2,3}(?:[\s-]\d{2,3}){1,3}\b"
        ),
        "identifier",
        0.85,
    ),
]


def regex_detections(text: str) -> list[dict[str, object]]:
    """Return raw detection dicts ``{start, end, entity_type, score, text, source}``.

    Returns dicts (not :class:`Detection`) to avoid an import cycle with
    ``detector`` — the caller converts.
    """
    if not text:
        return []
    out: list[dict[str, object]] = []
    for name, pattern, entity_type, score in _REGIONAL_PATTERNS:
        for match in pattern.finditer(text):
            # Many patterns have a capture group holding the identifier —
            # prefer group(1) when available so we redact just the value
            # rather than surrounding context like "TFN is 123 456 789".
            # Calc-safe patterns (currency, percentage) match the whole span
            # so the full value is inventoried.
            if match.groups() and entity_type not in ("currency_amount", "percentage"):
                start, end = match.span(1)
            else:
                start, end = match.span()
            value = text[start:end]
            final_score = score
            check = _CHECKS.get(name)
            if check is not None:
                final_score *= check(value).multiplier
            out.append(
                {
                    "start": start,
                    "end": end,
                    "entity_type": entity_type,
                    "score": final_score,
                    "text": value,
                    "source": f"regex:{name}",
                }
            )
    return out
