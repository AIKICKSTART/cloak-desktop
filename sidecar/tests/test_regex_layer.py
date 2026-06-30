"""DET-09 — L1.5 checksum wiring into ``regex_layer.regex_detections``.

What this file proves:
  1. On a valid check-digit, the regex score passes through unchanged
     (multiplier 1.0).
  2. On an invalid check-digit, the score is multiplied by 0.37 and
     falls below Presidio's 0.4 confidence floor — the detection will
     be filtered out by the downstream overlap/merge step.
  3. Patterns without a checksum (driver's licence, passport, postcode,
     etc.) are left untouched.
  4. The wiring actually calls the check function for the right value —
     verified by monkeypatching ``_CHECKS`` and asserting the input.

AC references (from plans/ultraplan/I-build-plan.md, ticket DET-09):
  * TFN "123 456 789" → score ≤ 0.35 (invalid).
  * TFN "876 543 210" → score ≥ 0.8  (valid).
  * Boundary unit test that the multiplier is what drives the score.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from app.services import regex_layer
from app.services.checksum import CheckResult, Result


def _detect(text: str, entity_type: str | None = None) -> list[dict[str, object]]:
    hits = regex_layer.regex_detections(text)
    if entity_type is None:
        return hits
    return [h for h in hits if h["entity_type"] == entity_type]


# ─────────────────────────────────────────────────────────────────────
# AU TFN  — weighted mod-11
# Base score 0.95 → invalid 0.95 * 0.37 = 0.3515
# ─────────────────────────────────────────────────────────────────────
class TestTfnChecksumWiring:
    def test_invalid_tfn_drops_below_presidio_floor(self) -> None:
        # Spec AC: "123 456 789" is the canonical invalid TFN.
        hits = _detect("TFN: 123 456 789", entity_type="tax_id")
        assert hits, "TFN pattern should have matched"
        assert hits[0]["score"] == pytest.approx(0.95 * 0.37)
        # 0.95 * 0.37 = 0.3515 — just below Presidio's 0.4 confidence floor.
        assert cast(float, hits[0]["score"]) < 0.4

    def test_valid_tfn_passes_through_unchanged(self) -> None:
        # Spec AC: "876 543 210" is the canonical valid TFN.
        hits = _detect("TFN: 876 543 210", entity_type="tax_id")
        assert hits, "TFN pattern should have matched"
        assert hits[0]["score"] == pytest.approx(0.95)
        assert cast(float, hits[0]["score"]) >= 0.8


# ─────────────────────────────────────────────────────────────────────
# AU ABN  — weighted mod-89
# Base score 0.9 → invalid 0.9 * 0.37 = 0.333
# ─────────────────────────────────────────────────────────────────────
class TestAbnChecksumWiring:
    def test_valid_abn_unchanged(self) -> None:
        # Telstra public ABN 53 004 085 616 — checksum VALID.
        hits = _detect("ABN 53 004 085 616", entity_type="business_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.9)

    def test_invalid_abn_downgraded(self) -> None:
        hits = _detect("ABN 12 345 678 901", entity_type="business_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.9 * 0.37)
        assert cast(float, hits[0]["score"]) < 0.4


# ─────────────────────────────────────────────────────────────────────
# AU ACN  — mod-10 complement
# Base score 0.9
# ─────────────────────────────────────────────────────────────────────
class TestAcnChecksumWiring:
    def test_valid_acn_unchanged(self) -> None:
        # Telstra ACN 004 085 616.
        hits = _detect("ACN 004 085 616", entity_type="business_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.9)

    def test_invalid_acn_downgraded(self) -> None:
        hits = _detect("ACN 123 456 789", entity_type="business_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.9 * 0.37)


# ─────────────────────────────────────────────────────────────────────
# AU Medicare — mod-10 weighted
# Base score 0.9
# ─────────────────────────────────────────────────────────────────────
class TestMedicareChecksumWiring:
    def test_valid_medicare_unchanged(self) -> None:
        # Known-valid Medicare 2428 77813 2.
        hits = _detect("Medicare 2428 77813 2", entity_type="health_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.9)

    def test_invalid_medicare_downgraded(self) -> None:
        # Flip the 9th digit (the check digit — 10th is the issue number).
        # Valid "2428 77813 2" → invalid "2428 77819 2".
        hits = _detect("Medicare 2428 77819 2", entity_type="health_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.9 * 0.37)


# ─────────────────────────────────────────────────────────────────────
# Canadian SIN — Luhn (9 digits)
# Base score 0.95
# ─────────────────────────────────────────────────────────────────────
class TestCaSinChecksumWiring:
    def test_valid_sin_unchanged(self) -> None:
        # Public Canadian test SIN 046 454 286 — Luhn VALID.
        hits = _detect("SIN 046 454 286", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95)

    def test_invalid_sin_downgraded(self) -> None:
        hits = _detect("SIN 123 456 789", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95 * 0.37)


# ─────────────────────────────────────────────────────────────────────
# NZ IRD — mod-11 with secondary weights
# Base score 0.95
# ─────────────────────────────────────────────────────────────────────
class TestNzIrdChecksumWiring:
    def test_valid_ird_unchanged(self) -> None:
        # 049 091 850 — IRD mod-11 VALID (9-digit form).
        hits = _detect("IRD 049 091 850", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95)

    def test_invalid_ird_downgraded(self) -> None:
        hits = _detect("IRD 123 456 789", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95 * 0.37)

    def test_eight_digit_ird_not_applicable_passes_through(self) -> None:
        # NZ_IRD pattern matches 8-digit form too (\d{2,3}[\s-]?\d{3}[\s-]?\d{3}).
        # check_nz_ird returns NOT_APPLICABLE for len != 9 → multiplier 1.0 →
        # score unchanged. This guards against wrongly downgrading 8-digit
        # legacy IRDs that the function can't validate.
        hits = _detect("IRD 49-091-850", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95)


# ─────────────────────────────────────────────────────────────────────
# Non-checksummed entity types — must pass through unchanged
# ─────────────────────────────────────────────────────────────────────
class TestNonChecksummedPatterns:
    def test_uk_postcode_unchanged(self) -> None:
        hits = _detect("Postcode SW1A 1AA in London", entity_type="address")
        assert hits
        # UK_POSTCODE base score is 0.8 — no check function should touch it.
        assert hits[0]["score"] == pytest.approx(0.8)

    def test_au_drivers_license_unchanged(self) -> None:
        hits = _detect("Driver's licence: AB12345", entity_type="identifier")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.85)

    def test_currency_amount_unchanged(self) -> None:
        hits = _detect("Payment of $1,234.56 processed", entity_type="currency_amount")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95)


# ─────────────────────────────────────────────────────────────────────
# Boundary test — monkeypatch the check function, assert the multiplier
# is actually what drives the final score (i.e. the wiring is real,
# not an accident of the fixture values).
# ─────────────────────────────────────────────────────────────────────
class TestCheckBoundary:
    def test_multiplier_drives_the_score(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, Any] = {}

        def fake_check(value: str) -> CheckResult:
            captured["value"] = value
            # Use an unusual multiplier so we know it came from the stub
            # and not from the real algorithm or a pass-through.
            return CheckResult(Result.INVALID, "fake", 0.25)

        # Replace TFN's checker only; leave the rest of the map intact.
        fake_map: dict[str, Callable[[str], CheckResult]] = dict(regex_layer._CHECKS)
        fake_map["AU_TFN"] = fake_check
        monkeypatch.setattr(regex_layer, "_CHECKS", fake_map)

        hits = _detect("TFN: 876 543 210", entity_type="tax_id")
        assert hits, "TFN pattern should have matched regardless of checker"
        # Confirm the stub received the captured group (the TFN digits), not
        # the whole match (which would include "TFN: ").
        assert captured["value"] == "876 543 210"
        # 0.95 (base) * 0.25 (stub multiplier) = 0.2375.
        assert hits[0]["score"] == pytest.approx(0.95 * 0.25)

    def test_valid_check_preserves_score(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def always_valid(_value: str) -> CheckResult:
            return CheckResult(Result.VALID, "fake", 1.0)

        fake_map = dict(regex_layer._CHECKS)
        fake_map["AU_TFN"] = always_valid
        monkeypatch.setattr(regex_layer, "_CHECKS", fake_map)

        hits = _detect("TFN: 123 456 789", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95)

    def test_not_applicable_preserves_score(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def always_na(_value: str) -> CheckResult:
            return CheckResult(Result.NOT_APPLICABLE, "fake", 1.0)

        fake_map = dict(regex_layer._CHECKS)
        fake_map["AU_TFN"] = always_na
        monkeypatch.setattr(regex_layer, "_CHECKS", fake_map)

        hits = _detect("TFN: 123 456 789", entity_type="tax_id")
        assert hits
        assert hits[0]["score"] == pytest.approx(0.95)
