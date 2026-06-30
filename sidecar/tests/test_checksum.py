"""Tests for L1.5 checksum validator.

Every check_* function in app.services.checksum returns a CheckResult whose
.result is one of:
    VALID           - algorithm passed, multiplier 1.0 (score passes through)
    INVALID         - algorithm failed, multiplier 0.37 (score drops below 0.4 floor)
    NOT_APPLICABLE  - input doesn't fit the algorithm (wrong length, non-digit)

Fixtures below are public, widely-cited test identifiers:
    TFN 876 543 210            - public ATO sample, weighted mod-11 = 0
    ABN 53 004 085 616         - canonical ABR/ATO test number, weighted mod-89 = 0
    ACN 004 085 616            - ASIC-format derivative; weighted mod-10 check digit = 6
    Medicare 2428 77804 1      - constructed: first 8 weighted mod-10 = 4, issue = 1
    Luhn 4242 4242 4242 4242   - Stripe/VISA canonical test card
    Canadian SIN 046 454 286   - Luhn-valid 9-digit fixture
    IBAN GB82 WEST 1234 5698 7654 32 - ISO 13616 example, mod-97 = 1
    NZ IRD 49-091-850-7        - constructed: weighted mod-11 remainder 4, check = 7
    BSB 082-001                - NAB Melbourne Head Office (present in seed directory)
"""
from __future__ import annotations

import pytest

from app.services.checksum import (
    CheckResult,
    Result,
    check_abn,
    check_acn,
    check_bsb,
    check_iban,
    check_luhn,
    check_medicare,
    check_nz_ird,
    check_tfn,
)

# --------------------------------------------------------------------------- #
# Shared assertions                                                           #
# --------------------------------------------------------------------------- #

VALID_MULTIPLIER = 1.0
INVALID_MULTIPLIER = 0.37  # mirrors app.services.checksum._INVALID_MULTIPLIER
NA_MULTIPLIER = 1.0


def _assert_valid(r: CheckResult, algo: str) -> None:
    assert r.result is Result.VALID, f"{algo} expected VALID, got {r}"
    assert r.algorithm == algo
    assert r.multiplier == VALID_MULTIPLIER


def _assert_invalid(r: CheckResult, algo: str) -> None:
    assert r.result is Result.INVALID, f"{algo} expected INVALID, got {r}"
    assert r.algorithm == algo
    assert r.multiplier == INVALID_MULTIPLIER


def _assert_na(r: CheckResult, algo: str) -> None:
    assert r.result is Result.NOT_APPLICABLE, f"{algo} expected NOT_APPLICABLE, got {r}"
    assert r.algorithm == algo
    assert r.multiplier == NA_MULTIPLIER


# --------------------------------------------------------------------------- #
# DET-01 — check_tfn                                                          #
# --------------------------------------------------------------------------- #


class TestCheckTfn:
    def test_valid_ato_sample(self) -> None:
        _assert_valid(check_tfn("876543210"), "tfn")

    def test_valid_second_sample(self) -> None:
        _assert_valid(check_tfn("123456782"), "tfn")

    def test_valid_with_spaces(self) -> None:
        _assert_valid(check_tfn("876 543 210"), "tfn")

    def test_valid_with_hyphens(self) -> None:
        _assert_valid(check_tfn("876-543-210"), "tfn")

    def test_off_by_one_digit_invalid(self) -> None:
        _assert_invalid(check_tfn("123456789"), "tfn")

    def test_all_zeros_invalid(self) -> None:
        # All-zeros trivially passes mod-11, but is obviously not a real TFN.
        # The algorithm considers it VALID mathematically. This test pins the
        # math; higher layers (regex context words) reject trivial numbers.
        _assert_valid(check_tfn("000000000"), "tfn")

    def test_wrong_length_8_digits_na(self) -> None:
        _assert_na(check_tfn("12345678"), "tfn")

    def test_wrong_length_10_digits_na(self) -> None:
        _assert_na(check_tfn("1234567890"), "tfn")

    def test_empty_string_na(self) -> None:
        _assert_na(check_tfn(""), "tfn")

    def test_non_digit_only_na(self) -> None:
        _assert_na(check_tfn("abcdefghi"), "tfn")

    def test_algorithm_name_exact(self) -> None:
        assert check_tfn("876543210").algorithm == "tfn"


# --------------------------------------------------------------------------- #
# DET-02 — check_abn                                                          #
# --------------------------------------------------------------------------- #


class TestCheckAbn:
    def test_valid_canonical(self) -> None:
        _assert_valid(check_abn("53004085616"), "abn")

    def test_valid_with_spaces(self) -> None:
        _assert_valid(check_abn("53 004 085 616"), "abn")

    def test_off_by_one_digit_invalid(self) -> None:
        _assert_invalid(check_abn("53004085615"), "abn")

    def test_wrong_length_10_digits_na(self) -> None:
        _assert_na(check_abn("5300408561"), "abn")

    def test_wrong_length_12_digits_na(self) -> None:
        _assert_na(check_abn("530040856160"), "abn")

    def test_empty_na(self) -> None:
        _assert_na(check_abn(""), "abn")

    def test_algorithm_name_exact(self) -> None:
        assert check_abn("53004085616").algorithm == "abn"


# --------------------------------------------------------------------------- #
# DET-03 — check_acn                                                          #
# --------------------------------------------------------------------------- #


class TestCheckAcn:
    def test_valid_asic_sample(self) -> None:
        _assert_valid(check_acn("004085616"), "acn")

    def test_valid_with_spaces(self) -> None:
        _assert_valid(check_acn("004 085 616"), "acn")

    def test_off_by_one_digit_invalid(self) -> None:
        _assert_invalid(check_acn("004085615"), "acn")

    def test_wrong_length_8_digits_na(self) -> None:
        _assert_na(check_acn("00408561"), "acn")

    def test_wrong_length_10_digits_na(self) -> None:
        _assert_na(check_acn("0040856160"), "acn")

    def test_empty_na(self) -> None:
        _assert_na(check_acn(""), "acn")

    def test_algorithm_name_exact(self) -> None:
        assert check_acn("004085616").algorithm == "acn"


# --------------------------------------------------------------------------- #
# DET-04 — check_medicare                                                     #
# --------------------------------------------------------------------------- #


class TestCheckMedicare:
    def test_valid_constructed_sample(self) -> None:
        _assert_valid(check_medicare("2428778041"), "medicare")

    def test_valid_with_spaces(self) -> None:
        # Common card-face format: "2428 77804 1"
        _assert_valid(check_medicare("2428 77804 1"), "medicare")

    def test_off_by_one_check_digit_invalid(self) -> None:
        _assert_invalid(check_medicare("2428778051"), "medicare")

    def test_different_issue_number_still_valid(self) -> None:
        # 10th digit is the issue number, not part of the checksum.
        # Same first 9 with issue 5 instead of 1 must still pass.
        _assert_valid(check_medicare("2428778045"), "medicare")

    def test_wrong_length_9_digits_na(self) -> None:
        _assert_na(check_medicare("242877804"), "medicare")

    def test_wrong_length_11_digits_na(self) -> None:
        _assert_na(check_medicare("24287780411"), "medicare")

    def test_empty_na(self) -> None:
        _assert_na(check_medicare(""), "medicare")

    def test_algorithm_name_exact(self) -> None:
        assert check_medicare("2428778041").algorithm == "medicare"


# --------------------------------------------------------------------------- #
# DET-05 — check_luhn                                                         #
# --------------------------------------------------------------------------- #


class TestCheckLuhn:
    def test_valid_visa_test_card(self) -> None:
        _assert_valid(check_luhn("4242424242424242"), "luhn")

    def test_valid_with_spaces(self) -> None:
        _assert_valid(check_luhn("4242 4242 4242 4242"), "luhn")

    def test_valid_with_hyphens(self) -> None:
        _assert_valid(check_luhn("4242-4242-4242-4242"), "luhn")

    def test_valid_canadian_sin_9_digits(self) -> None:
        _assert_valid(check_luhn("046454286"), "luhn")

    def test_off_by_one_invalid(self) -> None:
        _assert_invalid(check_luhn("4242424242424241"), "luhn")

    def test_short_14_digit_card(self) -> None:
        # Diners Club 14-digit Luhn-valid fixture (ending in 1, standard test).
        # 3056 9309 0259 04 is a canonical Diners test card.
        _assert_valid(check_luhn("30569309025904"), "luhn")

    def test_too_short_na(self) -> None:
        _assert_na(check_luhn("12345678"), "luhn")

    def test_too_long_na(self) -> None:
        _assert_na(check_luhn("12345678901234567890"), "luhn")

    def test_empty_na(self) -> None:
        _assert_na(check_luhn(""), "luhn")

    def test_algorithm_name_exact(self) -> None:
        assert check_luhn("4242424242424242").algorithm == "luhn"


# --------------------------------------------------------------------------- #
# DET-06 — check_iban                                                         #
# --------------------------------------------------------------------------- #


class TestCheckIban:
    def test_valid_uk_example(self) -> None:
        _assert_valid(check_iban("GB82WEST12345698765432"), "iban")

    def test_valid_with_spaces(self) -> None:
        _assert_valid(check_iban("GB82 WEST 1234 5698 7654 32"), "iban")

    def test_valid_lowercase(self) -> None:
        # ISO 13616 is uppercase; we normalise.
        _assert_valid(check_iban("gb82west12345698765432"), "iban")

    def test_off_by_one_digit_invalid(self) -> None:
        _assert_invalid(check_iban("GB82WEST12345698765431"), "iban")

    def test_too_short_na(self) -> None:
        _assert_na(check_iban("GB82WEST12"), "iban")

    def test_too_long_na(self) -> None:
        # Max IBAN length is 34.
        _assert_na(check_iban("GB82WEST12345698765432XXXXXXXXXXXXXXXX"), "iban")

    def test_no_country_code_na(self) -> None:
        # First two characters must be letters (country code).
        _assert_na(check_iban("1234WEST12345698765432"), "iban")

    def test_no_check_digits_na(self) -> None:
        # Positions 3-4 must be digits.
        _assert_na(check_iban("GBXXWEST12345698765432"), "iban")

    def test_empty_na(self) -> None:
        _assert_na(check_iban(""), "iban")

    def test_algorithm_name_exact(self) -> None:
        assert check_iban("GB82WEST12345698765432").algorithm == "iban"


# --------------------------------------------------------------------------- #
# DET-07 — check_nz_ird                                                       #
# --------------------------------------------------------------------------- #


class TestCheckNzIrd:
    def test_valid_constructed(self) -> None:
        _assert_valid(check_nz_ird("490918507"), "nz_ird")

    def test_valid_with_hyphens(self) -> None:
        _assert_valid(check_nz_ird("49-091-850-7"), "nz_ird")

    def test_off_by_one_check_digit_invalid(self) -> None:
        _assert_invalid(check_nz_ird("490918508"), "nz_ird")

    def test_wrong_length_7_digits_na(self) -> None:
        _assert_na(check_nz_ird("4909185"), "nz_ird")

    def test_wrong_length_10_digits_na(self) -> None:
        _assert_na(check_nz_ird("4909185070"), "nz_ird")

    def test_empty_na(self) -> None:
        _assert_na(check_nz_ird(""), "nz_ird")

    def test_algorithm_name_exact(self) -> None:
        assert check_nz_ird("490918507").algorithm == "nz_ird"

    def test_all_zeros_primary_remainder_zero_valid(self) -> None:
        # Exercises the ``remainder == 0 -> expected = 0`` primary branch.
        # First 8 are all zeros so weighted sum is 0 (mod 11 = 0).
        _assert_valid(check_nz_ird("000000000"), "nz_ird")

    def test_secondary_weights_path_valid(self) -> None:
        # Exercises the ``remainder == 1 -> secondary weights`` branch.
        # First 8 = 40000000:
        #   primary:   4*3 = 12, 12 % 11 = 1  -> enters secondary
        #   secondary: 4*7 = 28, 28 % 11 = 6  -> expected check = 11-6 = 5
        _assert_valid(check_nz_ird("400000005"), "nz_ird")

    def test_secondary_weights_path_invalid(self) -> None:
        # Same first 8 as above but with wrong check digit.
        _assert_invalid(check_nz_ird("400000004"), "nz_ird")

    def test_double_remainder_one_is_invalid(self) -> None:
        # First 8 = 00009000 -> primary sum = 5*9 = 45, 45%11 = 1 (enter secondary);
        # secondary sum = 5*9 = 45, 45%11 = 1 -> per IRD spec, invalid IRD.
        # Check digit doesn't matter (the algorithm short-circuits before using it).
        _assert_invalid(check_nz_ird("000090000"), "nz_ird")
        _assert_invalid(check_nz_ird("000090007"), "nz_ird")


# --------------------------------------------------------------------------- #
# DET-08 — check_bsb (directory lookup)                                       #
# --------------------------------------------------------------------------- #


@pytest.fixture
def bsb_directory() -> dict[str, dict[str, str]]:
    """Minimal in-memory directory mirroring bsb_directory.json schema."""
    return {
        "082-001": {"bank": "NAB", "branch": "Melbourne", "state": "VIC"},
        "062-000": {"bank": "CBA", "branch": "Sydney", "state": "NSW"},
        "032-000": {"bank": "Westpac", "branch": "NSW HO", "state": "NSW"},
    }


class TestCheckBsb:
    def test_valid_present_in_directory(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        _assert_valid(check_bsb("082-001", bsb_directory), "bsb")

    def test_valid_without_hyphen(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        _assert_valid(check_bsb("082001", bsb_directory), "bsb")

    def test_valid_with_spaces(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        _assert_valid(check_bsb("082 001", bsb_directory), "bsb")

    def test_invalid_absent_from_directory(
        self, bsb_directory: dict[str, dict[str, str]]
    ) -> None:
        _assert_invalid(check_bsb("999-999", bsb_directory), "bsb")

    def test_wrong_length_5_digits_na(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        _assert_na(check_bsb("08200", bsb_directory), "bsb")

    def test_wrong_length_7_digits_na(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        _assert_na(check_bsb("0820010", bsb_directory), "bsb")

    def test_empty_directory_still_lookups(self) -> None:
        # A structurally-valid BSB (6 digits) against an empty directory is
        # INVALID, not NOT_APPLICABLE - we know the shape but can't confirm.
        _assert_invalid(check_bsb("082-001", {}), "bsb")

    def test_empty_code_na(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        _assert_na(check_bsb("", bsb_directory), "bsb")

    def test_algorithm_name_exact(self, bsb_directory: dict[str, dict[str, str]]) -> None:
        assert check_bsb("082-001", bsb_directory).algorithm == "bsb"


# --------------------------------------------------------------------------- #
# Cross-cutting: multiplier is exactly 0.37 so that 0.95 * 0.37 = 0.35        #
# (just below Presidio's 0.4 floor).                                          #
# --------------------------------------------------------------------------- #


class TestInvalidMultiplier:
    def test_tfn_invalid_multiplier_drops_below_presidio_floor(self) -> None:
        r = check_tfn("123456789")
        # Simulate regex score 0.95 being multiplied by the checksum outcome.
        effective = 0.95 * r.multiplier
        assert effective < 0.4

    def test_valid_multiplier_preserves_score(self) -> None:
        r = check_tfn("876543210")
        effective = 0.95 * r.multiplier
        assert effective == pytest.approx(0.95)

    def test_na_multiplier_preserves_score(self) -> None:
        r = check_tfn("12345678")
        effective = 0.95 * r.multiplier
        assert effective == pytest.approx(0.95)
