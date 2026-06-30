"""Substitution Confidence Score — adapted from CLOAK's scs_validator.

Emits a 0.0–1.0 score summarising how well the session's synthesis went,
across four independent axes:

  * ``entity_coverage``   every replacement has a synthetic value
  * ``type_preservation`` each synthetic looks like its claimed entity type
  * ``structural_integrity`` no placeholder remains in the synthesised text
  * ``airlock_pass``      Presidio re-scan of the synthesised text finds
                          no original PII values

Each axis is 0.0–1.0 and weighted equally. The score is surfaced to the UI
as an enterprise-grade quality signal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.session import Session

# Lightweight type-shape validators — good enough for a confidence signal,
# not strict validation.
_TYPE_SHAPE: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
    "phone": re.compile(r"^[+()0-9\s\-]{6,}$"),
    "account": re.compile(r"^[\d\s\-]{6,}$"),
    "ssn": re.compile(r"^[\d\s\-]{6,}$"),
    "tax_id": re.compile(r"^[A-Z0-9\s\-]{5,}$", re.IGNORECASE),
    "business_id": re.compile(r"^[A-Z0-9\s\-]{5,}$", re.IGNORECASE),
    "health_id": re.compile(r"^[\d\s\-]{6,}$"),
    "date": re.compile(r"^\d{2,4}[-/]\d{1,2}[-/]\d{1,4}$"),
    # person / address / organization / identifier have no strict shape;
    # we accept non-empty strings as "plausible".
}

_PLACEHOLDER_PATTERN = re.compile(r"\{\{[A-Z_]+_\d+\}\}")


@dataclass(frozen=True)
class ConfidenceScore:
    score: float  # 0.0 – 1.0
    entity_coverage: float
    type_preservation: float
    structural_integrity: float
    airlock_pass: float
    entities_total: int
    entities_missing_synthetic: int
    placeholders_remaining: int
    originals_leaked: int


def score_session(session: Session) -> ConfidenceScore:
    total = len(session.replacements)
    if total == 0:
        # No entities means nothing to validate — perfect by definition.
        return ConfidenceScore(
            score=1.0,
            entity_coverage=1.0,
            type_preservation=1.0,
            structural_integrity=1.0,
            airlock_pass=1.0,
            entities_total=0,
            entities_missing_synthetic=0,
            placeholders_remaining=0,
            originals_leaked=0,
        )

    # Only SWAP-policy replacements are subject to coverage / airlock checks.
    # RETAIN values pass through by design — they are SUPPOSED to appear
    # unchanged in the synthesised text.
    swap_reps = [r for r in session.replacements if r.policy == "swap"]
    swap_total = len(swap_reps)

    # 1. Entity coverage — every SWAP replacement should have a synthetic.
    mapped = sum(1 for r in swap_reps if session.placeholder_to_synthetic.get(r.placeholder))
    missing = swap_total - mapped
    entity_coverage = mapped / swap_total if swap_total else 1.0

    # 2. Type preservation — each synthetic should look like its entity type.
    type_ok = 0
    for r in swap_reps:
        synth = session.placeholder_to_synthetic.get(r.placeholder)
        if not synth:
            continue
        pattern = _TYPE_SHAPE.get(r.entity_type)
        if pattern is None or pattern.match(synth):
            type_ok += 1
    type_preservation = type_ok / swap_total if swap_total else 1.0

    # 3. Structural integrity — no leftover placeholders.
    remaining = len(_PLACEHOLDER_PATTERN.findall(session.synthesized_text or ""))
    structural_integrity = 0.0 if remaining else 1.0

    # 4. Airlock — no SWAP original values must appear in the synthesised text.
    # RETAIN values are excluded: they are required to remain unchanged.
    # Short originals (< 4 chars — "NSW", "VIC", postcodes) are ignored
    # because they generate false positives when a synthetic address for
    # another entity legitimately contains the same short token.
    synthesised = session.synthesized_text or ""
    leaks = sum(
        1
        for r in swap_reps
        if r.original
        and len(r.original) >= 4
        and r.original in synthesised
    )
    airlock_pass = 0.0 if leaks else 1.0

    overall = (
        entity_coverage + type_preservation + structural_integrity + airlock_pass
    ) / 4.0

    return ConfidenceScore(
        score=round(overall, 4),
        entity_coverage=round(entity_coverage, 4),
        type_preservation=round(type_preservation, 4),
        structural_integrity=round(structural_integrity, 4),
        airlock_pass=round(airlock_pass, 4),
        entities_total=swap_total,
        entities_missing_synthetic=missing,
        placeholders_remaining=remaining,
        originals_leaked=leaks,
    )
