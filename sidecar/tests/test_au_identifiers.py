"""DET-10..12 — AU driver's licence, passport, and phone recognizers.

AC references (plans/ultraplan/I-build-plan.md):
  DET-10  AU driver's licence — context-anchored, widened capture to accept
          NSW/QLD/WA/SA/TAS/ACT/NT all-digit formats and the VIC 4-digit+2-letter
          variant alongside the legacy letter-prefixed form. No checksum
          (no public algorithm for AU DLs).
  DET-11  AU passport — context-anchored, letter class excludes I/O/Q/S
          per DFAT to avoid 0/1/5 confusion.
  DET-12  AU phone — mobile, landline (incl. "(0X)" parens), and freecall
          13/1300/1800. Decision: stdlib regex only, no ``phonenumbers`` dep.
"""
from __future__ import annotations

from typing import cast

import pytest

from app.services.regex_layer import regex_detections


def _au_hits(text: str, source_prefix: str) -> list[dict[str, object]]:
    """Filter detections down to a specific AU pattern source."""
    return [
        h for h in regex_detections(text)
        if str(h.get("source", "")).endswith(source_prefix)
    ]


# ─────────────────────────────────────────────────────────────────────
# DET-10 — AU driver's licence
# ─────────────────────────────────────────────────────────────────────
class TestAuDriversLicence:
    def test_nsw_pure_digits_detected_with_context(self) -> None:
        hits = _au_hits(
            "NSW driver licence 12345678", "AU_DRIVERS_LICENSE"
        )
        assert hits, "NSW 8-digit licence should be detected with context"
        assert hits[0]["text"] == "12345678"
        assert cast(float, hits[0]["score"]) >= 0.8

    def test_vic_four_digits_two_letters(self) -> None:
        hits = _au_hits("Driver licence 1234AB", "AU_DRIVERS_LICENSE")
        assert hits
        assert hits[0]["text"] == "1234AB"

    def test_letter_prefixed_still_works(self) -> None:
        # Legacy "AB12345" format — must not regress.
        hits = _au_hits("Driver's licence AB12345", "AU_DRIVERS_LICENSE")
        assert hits
        assert hits[0]["text"] == "AB12345"

    def test_isolated_digits_not_matched(self) -> None:
        # No context keyword → pattern does not match. Stronger than the
        # plan AC of "score ≤ 0.35": the detection never fires at all.
        hits = _au_hits("12345678 is a product code", "AU_DRIVERS_LICENSE")
        assert not hits


# ─────────────────────────────────────────────────────────────────────
# DET-11 — AU passport
# ─────────────────────────────────────────────────────────────────────
class TestAuPassport:
    def test_valid_prefix_detected(self) -> None:
        # N (N-series general-issue) is a common valid prefix.
        hits = _au_hits("Passport: N1234567", "AU_PASSPORT")
        assert hits
        assert hits[0]["text"] == "N1234567"
        assert cast(float, hits[0]["score"]) >= 0.8

    def test_two_letter_prefix_detected(self) -> None:
        # DFAT allows two-letter prefixes (e.g. PA1234567).
        hits = _au_hits("Passport PA1234567", "AU_PASSPORT")
        assert hits
        assert hits[0]["text"] == "PA1234567"

    @pytest.mark.parametrize("prefix", ["I", "O", "Q", "S"])
    def test_excluded_letters_not_matched(self, prefix: str) -> None:
        # DFAT avoids these to prevent 0/1/5 visual confusion. The letter
        # class must reject both upper and lower case under IGNORECASE.
        hits = _au_hits(f"Passport: {prefix}1234567", "AU_PASSPORT")
        assert not hits, f"Prefix {prefix!r} must be excluded by DFAT rules"

    def test_no_context_no_match(self) -> None:
        hits = _au_hits("N1234567 appeared in the log", "AU_PASSPORT")
        assert not hits


# ─────────────────────────────────────────────────────────────────────
# DET-12 — AU phone (mobile, landline, freecall)
# ─────────────────────────────────────────────────────────────────────
class TestAuMobile:
    def test_spaced_mobile(self) -> None:
        hits = _au_hits("Call 0412 345 678 today", "AU_MOBILE")
        assert hits
        assert hits[0]["entity_type"] == "phone"

    def test_international_mobile(self) -> None:
        hits = _au_hits("Ring +61 412 345 678", "AU_MOBILE")
        assert hits


class TestAuLandline:
    def test_parens_area_code(self) -> None:
        # AC: "(02) 9876 5432" — the dominant Australian print format.
        hits = _au_hits("(02) 9876 5432", "AU_PHONE")
        assert hits
        assert hits[0]["entity_type"] == "phone"
        assert hits[0]["text"] == "(02) 9876 5432"

    def test_plain_landline(self) -> None:
        hits = _au_hits("02 9876 5432", "AU_PHONE")
        assert hits

    def test_international_landline(self) -> None:
        hits = _au_hits("+61 2 9876 5432", "AU_PHONE")
        assert hits


class TestAuFreecall:
    def test_1300(self) -> None:
        hits = _au_hits("1300 555 666", "AU_FREECALL")
        assert hits
        assert hits[0]["entity_type"] == "phone"

    def test_1800(self) -> None:
        hits = _au_hits("1800 123 456", "AU_FREECALL")
        assert hits

    def test_13_short_form(self) -> None:
        hits = _au_hits("Call 13 12 32 for info", "AU_FREECALL")
        assert hits
        assert cast(str, hits[0]["text"]).strip() == "13 12 32"


class TestAuPhoneNegatives:
    def test_bare_nine_digits_not_a_phone(self) -> None:
        # AC: a 9-digit run without AU prefix must not match any phone pattern.
        text = "Ref 123456789 in the ledger"
        mobile = _au_hits(text, "AU_MOBILE")
        landline = _au_hits(text, "AU_PHONE")
        freecall = _au_hits(text, "AU_FREECALL")
        assert not mobile and not landline and not freecall
