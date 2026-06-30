"""L1.5 checksum validator - AU + generic identifier check-digit layer.

Spec:
    plans/ultraplan/G-adr-0004-au-detection.md section 3
    plans/ultraplan/G-au-model-shortlist.md section 5
    plans/ultraplan/I-build-plan.md - tickets DET-01..08

Role:
    Between L1 regex and L2 Presidio, downgrade regex detections whose
    check-digit does not validate. A failed checksum multiplies confidence
    by ``_INVALID_MULTIPLIER`` (0.37), pushing 0.95-confidence matches below
    Presidio's 0.4 minimum - they disappear unless a higher layer reinstates.

Phase 5 adds generator counterparts (``generate_valid_abn`` and
``generate_valid_acn``) used by the deterministic entity engine to
emit synthetic IDs that pass the same validators that guard detection.
Each generator is seeded from the caller's :class:`random.Random` so
output is deterministic per ``(session, original)``. Phase 8 removed
the TFN and Medicare generators — those classes are downgraded to a
digit-mask surrogate because no public authoritative nonissuance
proof exists (see :mod:`entity_generators.mask_surrogate`).

Dependencies:
    Pure standard library. No third-party imports permitted in this module -
    trust-boundary code must be auditable end-to-end. Reference cross-check:
    ``mcp-pii-guard-au`` (MIT, v0.2.0) and Presidio's AU recognizer sources.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from random import Random
from typing import Final


class Result(Enum):
    """Checksum outcome - drives the confidence multiplier."""

    VALID = "valid"
    INVALID = "invalid"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class CheckResult:
    """Return value for every check_* function."""

    result: Result
    algorithm: str
    multiplier: float


_INVALID_MULTIPLIER: Final[float] = 0.37
"""Chosen so a default 0.95 regex match becomes 0.35 - just below Presidio's 0.4 floor."""

_VALID_MULTIPLIER: Final[float] = 1.0
_NA_MULTIPLIER: Final[float] = 1.0


def _digits_only(s: str) -> str:
    """Strip everything but ASCII digits. Pure stdlib - no regex."""
    return "".join(c for c in s if c.isdigit())


def _alnum_upper(s: str) -> str:
    """Uppercase, retain ASCII alphanumerics only."""
    return "".join(c for c in s.upper() if c.isalnum())


def _valid(algo: str) -> CheckResult:
    return CheckResult(Result.VALID, algo, _VALID_MULTIPLIER)


def _invalid(algo: str) -> CheckResult:
    return CheckResult(Result.INVALID, algo, _INVALID_MULTIPLIER)


def _na(algo: str) -> CheckResult:
    return CheckResult(Result.NOT_APPLICABLE, algo, _NA_MULTIPLIER)


def check_tfn(digits: str) -> CheckResult:
    """Australian Tax File Number - weighted mod-11.

    Weights: ``[1, 4, 3, 7, 5, 8, 6, 9, 10]`` applied to the 9 digits.
    Sum mod 11 must be 0. Spec: ATO public TFN algorithm.

    Phase I ticket DET-01.
    """
    cleaned = _digits_only(digits)
    if len(cleaned) != 9:
        return _na("tfn")
    weights = (1, 4, 3, 7, 5, 8, 6, 9, 10)
    total = sum(int(d) * w for d, w in zip(cleaned, weights, strict=True))
    return _valid("tfn") if total % 11 == 0 else _invalid("tfn")


def check_abn(digits: str) -> CheckResult:
    """Australian Business Number - weighted mod-89.

    Subtract 1 from the first digit. Weights:
    ``[10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]`` applied to the 11 digits.
    Sum mod 89 must be 0. Spec: ABR public algorithm.

    Phase I ticket DET-02.
    """
    cleaned = _digits_only(digits)
    if len(cleaned) != 11:
        return _na("abn")
    weights = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
    values = [int(d) for d in cleaned]
    values[0] -= 1
    total = sum(v * w for v, w in zip(values, weights, strict=True))
    return _valid("abn") if total % 89 == 0 else _invalid("abn")


def check_acn(digits: str) -> CheckResult:
    """Australian Company Number - mod-10 with reverse weights.

    Weights: ``[8, 7, 6, 5, 4, 3, 2, 1]`` applied to the first 8 of 9 digits.
    Expected 9th digit = ``(10 - (sum mod 10)) mod 10``. Spec: ASIC public.

    Phase I ticket DET-03.
    """
    cleaned = _digits_only(digits)
    if len(cleaned) != 9:
        return _na("acn")
    weights = (8, 7, 6, 5, 4, 3, 2, 1)
    first_eight = [int(d) for d in cleaned[:8]]
    actual_check = int(cleaned[8])
    total = sum(v * w for v, w in zip(first_eight, weights, strict=True))
    expected = (10 - (total % 10)) % 10
    return _valid("acn") if expected == actual_check else _invalid("acn")


def check_medicare(digits: str) -> CheckResult:
    """Medicare card number - mod-10 weighted.

    Weights: ``[1, 3, 7, 9, 1, 3, 7, 9]`` applied to first 8 of 10 digits.
    The 9th digit equals ``sum mod 10``; 10th digit is the issue number, not
    part of the checksum. Spec: Services Australia + OAIC.

    Phase I ticket DET-04.
    """
    cleaned = _digits_only(digits)
    if len(cleaned) != 10:
        return _na("medicare")
    weights = (1, 3, 7, 9, 1, 3, 7, 9)
    first_eight = [int(d) for d in cleaned[:8]]
    actual_check = int(cleaned[8])
    total = sum(v * w for v, w in zip(first_eight, weights, strict=True))
    return _valid("medicare") if total % 10 == actual_check else _invalid("medicare")


def check_luhn(digits: str) -> CheckResult:
    """Standard Luhn - credit card numbers + Canadian SIN.

    Double every second digit from the right; if doubled > 9 subtract 9;
    total mod 10 must be 0. Spec: ISO/IEC 7812.

    Accepts 9-digit (Canadian SIN) and 13-19-digit (credit cards) inputs;
    all other lengths return NOT_APPLICABLE to cap false-positive surface.

    Phase I ticket DET-05.
    """
    cleaned = _digits_only(digits)
    length = len(cleaned)
    if length != 9 and not 13 <= length <= 19:
        return _na("luhn")
    total = 0
    for i, d in enumerate(reversed(cleaned)):
        n = int(d)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return _valid("luhn") if total % 10 == 0 else _invalid("luhn")


def check_iban(code: str) -> CheckResult:
    """International Bank Account Number - mod-97.

    Move first 4 chars to end, substitute ``A=10, B=11, ... Z=35``;
    numeric result mod 97 must equal 1. Spec: ISO 13616.

    Phase I ticket DET-06.
    """
    cleaned = _alnum_upper(code)
    # ISO 13616: IBAN length is country-specific, bounded to 15..34 chars.
    if not 15 <= len(cleaned) <= 34:
        return _na("iban")
    # Positions 1-2 must be a letter pair (country code); 3-4 must be digits.
    if not (cleaned[0].isalpha() and cleaned[1].isalpha()):
        return _na("iban")
    if not (cleaned[2].isdigit() and cleaned[3].isdigit()):
        return _na("iban")
    rearranged = cleaned[4:] + cleaned[:4]
    # Substitute letters: A=10 .. Z=35 via ord offset (ord('A') == 65 -> 10).
    numeric = "".join(
        str(ord(c) - 55) if c.isalpha() else c for c in rearranged
    )
    return _valid("iban") if int(numeric) % 97 == 1 else _invalid("iban")


def check_nz_ird(digits: str) -> CheckResult:
    """New Zealand IRD number - mod-11 weighted, 9-digit modern format.

    Primary weights: ``[3, 2, 7, 6, 5, 4, 3, 2]`` applied to first 8 digits.
    remainder = sum mod 11
        remainder == 0 -> expected check = 0
        remainder == 1 -> recompute with secondary weights ``[7, 4, 3, 2, 5, 2, 7, 6]``
        otherwise      -> expected check = 11 - remainder
    expected == 10 is invalid per IRD spec. Spec: IRD NZ public algorithm.

    Phase I ticket DET-07.
    """
    cleaned = _digits_only(digits)
    if len(cleaned) != 9:
        return _na("nz_ird")
    primary = (3, 2, 7, 6, 5, 4, 3, 2)
    first_eight = [int(d) for d in cleaned[:8]]
    actual_check = int(cleaned[8])
    total = sum(v * w for v, w in zip(first_eight, primary, strict=True))
    remainder = total % 11
    if remainder == 0:
        expected: int | None = 0
    elif remainder == 1:
        secondary = (7, 4, 3, 2, 5, 2, 7, 6)
        total2 = sum(v * w for v, w in zip(first_eight, secondary, strict=True))
        r2 = total2 % 11
        if r2 == 1:
            # Per IRD spec, a second remainder of 1 -> invalid IRD.
            return _invalid("nz_ird")
        expected = 0 if r2 == 0 else 11 - r2
    else:
        expected = 11 - remainder
    return _valid("nz_ird") if expected == actual_check else _invalid("nz_ird")


# --------------------------------------------------------------------------- #
# Phase 5 — generator counterparts                                            #
#                                                                             #
# Each emits a digit-string that the matching ``check_*`` returns VALID on.   #
# Callers pass their own seeded :class:`random.Random` so the engine's        #
# per-(session, original) determinism propagates end-to-end.                  #
# --------------------------------------------------------------------------- #


_ABN_WEIGHTS: Final = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
_ACN_WEIGHTS: Final = (8, 7, 6, 5, 4, 3, 2, 1)
# 19 * 75 = 1425 = 89*16 + 1, so 19^-1 mod 89 = 75. Used to close out ABN.
_ABN_LAST_WEIGHT_INV_MOD89: Final = 75


def generate_valid_abn(rng: Random) -> str:
    """Emit an 11-digit ABN that ``check_abn`` accepts as VALID.

    Picks the first 10 digits uniformly, applies the ``d[0] - 1``
    adjustment required by the ABR spec, then solves for d[10] using
    ``19^-1 mod 89 == 75``. Re-rolls when the solved digit > 9.
    """
    while True:
        digits = [rng.randint(0, 9) for _ in range(10)]
        values = list(digits)
        values[0] -= 1
        partial = sum(
            v * w for v, w in zip(values, _ABN_WEIGHTS[:10], strict=True)
        )
        d11 = (-partial * _ABN_LAST_WEIGHT_INV_MOD89) % 89
        if d11 < 10:
            return "".join(str(d) for d in digits) + str(d11)


def generate_valid_acn(rng: Random) -> str:
    """Emit a 9-digit ACN that ``check_acn`` accepts as VALID.

    Check digit is a straight mod-10 closure so no retry loop is needed.
    """
    first_eight = [rng.randint(0, 9) for _ in range(8)]
    total = sum(
        v * w for v, w in zip(first_eight, _ACN_WEIGHTS, strict=True)
    )
    check = (10 - (total % 10)) % 10
    return "".join(str(d) for d in first_eight) + str(check)


def check_bsb(code: str, directory: dict[str, dict[str, str]]) -> CheckResult:
    """Australian BSB - directory lookup, NOT a checksum.

    Validates against ``sidecar/app/data/bsb_directory.json`` (caller loads
    and passes the ``entries`` sub-dict). A BSB is VALID iff it appears in
    the directory under the normalised form ``NNN-NNN``. Any 6-digit input
    against an empty or non-matching directory is INVALID (we know the
    shape but cannot confirm the identity). Wrong-length input is
    NOT_APPLICABLE.

    Phase I ticket DET-08.
    """
    cleaned = _digits_only(code)
    if len(cleaned) != 6:
        return _na("bsb")
    normalised = f"{cleaned[:3]}-{cleaned[3:]}"
    return _valid("bsb") if normalised in directory else _invalid("bsb")
