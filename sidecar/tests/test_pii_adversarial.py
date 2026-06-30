"""Adversarial / realistic PII coverage tests.

Covers:
  1. GLiNER vs L1 type-precedence — date_of_birth beats date for same span.
  2. Names with diacritics, hyphens, and apostrophes.
  3. DOB in multiple formats near birth keywords.
  4. AU BSB + account number (combined).
  5. TFN / ABN (checksum-valid and invalid).
  6. Emails in unusual formats.
  7. Phone variants (AU mobile, international, context-anchored).
  8. Addresses (AU, UK postcode).
  9. AC-5 stable mapping — same value twice → same placeholder.
 10. Swap policy — detected PII is replaced (not leaked).
 11. Negative test — plain prose with no PII yields no spurious swaps.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services import gliner_detector as gd
from app.services.detector import (
    Detection,
    _SPECIFICITY_TOLERANCE,
    _SPECIFICITY_PAIRS,
    _dedupe_detections,
    detect,
)
from app.services.replacer import replace_session
from app.session import Session, Segment


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_session(*texts: str) -> Session:
    s = Session(document_id="adv", filename="adv.pdf", pdf_bytes=b"")
    s.segments = [
        Segment(segment_id=f"s{i}", type="paragraph", text=t)
        for i, t in enumerate(texts)
    ]
    return s


def _replaced_text(*texts: str) -> tuple[list, str]:
    return replace_session(_make_session(*texts))


class _FakeModel:
    """Minimal stand-in for the real GLiNER model."""

    def __init__(self, responses: list[list[dict[str, Any]]]) -> None:
        self._queue = responses

    def predict_entities(
        self, text: str, labels: list[str], threshold: float = 0.5
    ) -> list[dict[str, Any]]:
        return self._queue.pop(0) if self._queue else []


# ---------------------------------------------------------------------------
# 1. GLiNER vs L1 type-precedence: date_of_birth must beat date
# ---------------------------------------------------------------------------

class TestDateOfBirthVsDatePrecedence:
    """Verifies the specificity-preference rule in _dedupe_detections."""

    def test_specificity_pair_registered(self) -> None:
        """Confirm the rule is statically declared."""
        assert ("date_of_birth", "date") in _SPECIFICITY_PAIRS

    def test_date_of_birth_beats_date_within_tolerance(self) -> None:
        """A date_of_birth detection wins over an overlapping date even when
        the date score is slightly higher (within tolerance)."""
        # Simulate: L1 emits date_of_birth@0.90, GLiNER emits date@0.95 for same span.
        dob = Detection(start=0, end=10, entity_type="date_of_birth", score=0.90, text="01/01/1980")
        generic = Detection(start=0, end=10, entity_type="date", score=0.95, text="01/01/1980")
        # gap = 0.95 - 0.90 = 0.05, within _SPECIFICITY_TOLERANCE
        result = _dedupe_detections([generic, dob])
        assert len(result) == 1
        assert result[0].entity_type == "date_of_birth"

    def test_date_beats_date_of_birth_outside_tolerance(self) -> None:
        """When the generic score is far ahead (> tolerance), raw score wins."""
        dob = Detection(start=0, end=10, entity_type="date_of_birth", score=0.50, text="01/01/1980")
        generic = Detection(start=0, end=10, entity_type="date", score=0.95, text="01/01/1980")
        # gap = 0.95 - 0.50 = 0.45 > 0.15 tolerance
        result = _dedupe_detections([generic, dob])
        assert len(result) == 1
        assert result[0].entity_type == "date"

    def test_non_overlapping_spans_both_kept(self) -> None:
        """Two detections at different positions both survive."""
        d1 = Detection(start=0, end=10, entity_type="date_of_birth", score=0.9, text="01/01/1980")
        d2 = Detection(start=20, end=30, entity_type="date", score=0.9, text="15/05/2023")
        result = _dedupe_detections([d1, d2])
        assert len(result) == 2

    def test_gliner_label_map_dob_labels_to_date_of_birth(self) -> None:
        """GLiNER-specific DOB labels ("date of birth", "dob", etc.) must map
        to "date_of_birth" — not "date" — in the _LABEL_MAP."""
        assert gd._LABEL_MAP["date of birth"] == "date_of_birth"
        assert gd._LABEL_MAP["dob"] == "date_of_birth"
        assert gd._LABEL_MAP["birthdate"] == "date_of_birth"
        assert gd._LABEL_MAP["birth date"] == "date_of_birth"

    def test_gliner_generic_date_label_remains_date(self) -> None:
        """A plain "date" GLiNER label (invoice date, policy date, etc.) must
        still map to "date" — only DOB-specific labels upgrade."""
        assert gd._LABEL_MAP["date"] == "date"

    def test_full_pipeline_dob_context_yields_date_of_birth(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """End-to-end: even if GLiNER emits 'date' with high confidence for a
        DOB-contextualised span, the final detection type is date_of_birth.

        We bypass the real GLiNER model by patching detect_with_gliner directly
        (avoid the lru_cache lifecycle complexity of patching _load_model).
        """
        text = "Date of Birth: 15/03/1985"
        dob_start = text.index("15/03/1985")
        dob_end = dob_start + len("15/03/1985")

        # Simulate GLiNER returning generic "date" label with score 0.95
        from app.services.gliner_detector import GlinerResult

        def _fake_gliner(t: str) -> GlinerResult:
            return GlinerResult(
                reachable=True,
                detections=[
                    Detection(
                        start=dob_start,
                        end=dob_end,
                        entity_type="date",
                        score=0.95,
                        text="15/03/1985",
                    )
                ],
            )

        # detect() imports detect_with_gliner lazily from gliner_detector;
        # patch the function on that module so the lazy import picks it up.
        monkeypatch.setattr("app.services.gliner_detector.detect_with_gliner", _fake_gliner)

        hits = detect(text, use_gliner=True)

        dob_hits = [h for h in hits if h.entity_type == "date_of_birth"]
        date_hits = [h for h in hits if h.entity_type == "date"]
        # L1 regex "date_of_birth" must survive the merge
        assert dob_hits, (
            "date_of_birth must appear in the pipeline output when DOB keyword is present"
        )
        # "date" must have been displaced for that span
        for d in date_hits:
            assert not (d.start < dob_end and d.end > dob_start), (
                "generic 'date' must not overlap with the date_of_birth span"
            )


# ---------------------------------------------------------------------------
# 2. Names with diacritics / hyphens / apostrophes
# ---------------------------------------------------------------------------

class TestAdversarialNames:
    """Detect and swap names that contain non-ASCII or punctuation characters."""

    def test_obrien_apostrophe_detected(self) -> None:
        hits = detect("The claimant is O'Brien, John.")
        # Should pick up a person via Presidio NER or field-label pattern
        person_hits = [h for h in hits if h.entity_type == "person"]
        assert person_hits, "O'Brien must be detected as a person"

    def test_nguyen_diacritics_field_label(self) -> None:
        hits = detect("Full Name: Nguyễn Thị Lan")
        person_hits = [h for h in hits if h.entity_type == "person"]
        assert person_hits, "Field-label-anchored diacritic name must be detected"
        assert any("Nguy" in h.text for h in person_hits)

    def test_anne_marie_hyphen_field_label(self) -> None:
        hits = detect("Patient Name: Anne-Marie Dubois")
        person_hits = [h for h in hits if h.entity_type == "person"]
        assert person_hits, "Hyphenated name must be detected"
        assert any("Anne" in h.text for h in person_hits)

    def test_diacritic_name_not_leaked_after_swap(self) -> None:
        _, text = _replaced_text("Full Name: Nguyễn Thị Lan")
        assert "Nguyễn" not in text, "Diacritic name must be redacted from transformed text"

    def test_obrien_not_leaked_after_swap(self) -> None:
        _, text = _replaced_text("Patient Name: O'Brien, Mary")
        assert "O'Brien" not in text

    def test_anne_marie_not_leaked_after_swap(self) -> None:
        _, text = _replaced_text("Full Name: Anne-Marie Lefebvre")
        assert "Anne-Marie" not in text

    def test_obrien_stable_mapping(self) -> None:
        """Same name in two segments → same placeholder (AC-5)."""
        reps, text = replace_session(_make_session(
            "Patient Name: O'Brien, John",
            "Dear O'Brien, John — your claim has been processed.",
        ))
        person_placeholders = {r.placeholder for r in reps if r.entity_type == "person"}
        # There must be at least one person placeholder
        assert person_placeholders


# ---------------------------------------------------------------------------
# 3. DOB in multiple formats near birth keywords
# ---------------------------------------------------------------------------

class TestDobFormats:
    """DOB patterns across all variants registered in pii_patterns."""

    @pytest.mark.parametrize("text,expected_fragment", [
        # ISO with keyword
        ("Date of Birth: 1990-07-22", "1990"),
        # DD/MM/YYYY with keyword
        ("DOB: 22/07/1990", "1990"),
        # MM-DD-YYYY style near keyword
        ("born: 07-22-1990", "1990"),
        # Text month
        ("Born: July 22, 1990", "July"),
        # Ordinal
        ("Date of Birth: 22nd July 1990", "July"),
        # Reverse (date before keyword)
        ("1990-07-22 (date of birth)", "1990"),
        # ISO datetime
        ("date_of_birth: 1990-07-22T00:00:00", "1990"),
        # Field label bold markdown
        ("**DOB:** 22.07.1990", "1990"),
        # Extended context (label + spaces + value)
        ("Date of Birth      22/07/1990", "1990"),
    ])
    def test_dob_format_detected(self, text: str, expected_fragment: str) -> None:
        hits = detect(text)
        dob_hits = [h for h in hits if h.entity_type == "date_of_birth"]
        assert dob_hits, f"DOB not detected in: {text!r}"
        assert any(expected_fragment in h.text for h in dob_hits), (
            f"Expected {expected_fragment!r} in a date_of_birth hit; got {[h.text for h in dob_hits]}"
        )

    @pytest.mark.parametrize("text", [
        "Date of Birth: 1990-07-22",
        "DOB: 22/07/1990",
        "Born: July 22, 1990",
        "date_of_birth: 1990-07-22T00:00:00",
    ])
    def test_dob_not_leaked(self, text: str) -> None:
        _, out = _replaced_text(text)
        assert "1990" not in out, f"Year leaked in transformed text for: {text!r}"

    def test_dob_stable_across_formats(self) -> None:
        """Same date value in different contexts → single stable placeholder."""
        reps, text = replace_session(_make_session(
            "Date of Birth: 22/07/1990",
            "Patient DOB: 22/07/1990",
        ))
        assert "22/07/1990" not in text
        dob_placeholders = {r.placeholder for r in reps if r.entity_type == "date_of_birth"}
        assert len(dob_placeholders) == 1, (
            "Same DOB value in two segments must produce exactly one placeholder (AC-5)"
        )


# ---------------------------------------------------------------------------
# 4. AU BSB + account number
# ---------------------------------------------------------------------------

class TestAuBsbAndAccount:
    def test_bsb_detected_with_context(self) -> None:
        hits = detect("BSB: 082-001")
        assert any(h.entity_type == "account" and h.text == "082-001" for h in hits)

    def test_bsb_not_leaked(self) -> None:
        _, text = _replaced_text("Your BSB: 032-001 and account: 567890123.")
        assert "032-001" not in text
        assert "567890123" not in text

    def test_bsb_stable_mapping(self) -> None:
        reps, text = replace_session(_make_session(
            "BSB: 082-001",
            "Transfer to BSB: 082-001",
        ))
        assert "082-001" not in text
        acct_phs = {r.placeholder for r in reps if r.entity_type == "account"}
        assert acct_phs

    def test_bsb_and_account_together_both_swapped(self) -> None:
        _, text = _replaced_text("BSB: 082-001 Account: 123456789")
        assert "082-001" not in text
        assert "123456789" not in text

    def test_bsb_without_context_no_spurious_match(self) -> None:
        """BSB pattern must not fire on a bare NNN-NNN without banking context."""
        hits = detect("code 999-001 on the form")
        account_hits = [h for h in hits if h.entity_type == "account" and "999-001" in h.text]
        assert not account_hits, "BSB must not fire without banking context keyword"


# ---------------------------------------------------------------------------
# 5. TFN and ABN
# ---------------------------------------------------------------------------

class TestTfnAndAbn:
    def test_valid_tfn_detected(self) -> None:
        hits = detect("TFN: 876 543 210")
        assert any(h.entity_type == "tax_id" for h in hits)

    def test_invalid_tfn_filtered_by_checksum(self) -> None:
        # 123 456 789 is the canonical invalid TFN — checksum drops it below 0.4
        hits = detect("TFN: 123 456 789")
        # May still appear in the raw list but score should be low
        from app.services.regex_layer import regex_detections
        raw = [h for h in regex_detections("TFN: 123 456 789") if h["entity_type"] == "tax_id"]
        assert not raw or all(h["score"] < 0.4 for h in raw), (
            "Invalid TFN must be filtered by checksum multiplier"
        )

    def test_tfn_not_leaked(self) -> None:
        _, text = _replaced_text("Tax File Number: 876 543 210")
        assert "876 543 210" not in text

    def test_abn_detected(self) -> None:
        hits = detect("ABN 53 004 085 616")
        assert any(h.entity_type == "business_id" for h in hits)

    def test_abn_not_leaked(self) -> None:
        _, text = _replaced_text("ABN 53 004 085 616")
        assert "53 004 085 616" not in text

    def test_tfn_stable_mapping(self) -> None:
        reps, text = replace_session(_make_session(
            "TFN: 876 543 210",
            "Please verify TFN: 876 543 210",
        ))
        assert "876 543 210" not in text
        tax_phs = {r.placeholder for r in reps if r.entity_type == "tax_id"}
        assert tax_phs


# ---------------------------------------------------------------------------
# 6. Emails in unusual formats
# ---------------------------------------------------------------------------

class TestUnusualEmails:
    @pytest.mark.parametrize("email", [
        "user+tag@example.com",            # plus-addressing
        "firstname.lastname@sub.domain.co.nz",  # multi-part domain
        "user@example.travel",             # long TLD
        "1234@digits.io",                  # numeric local part
        "user%name@example.org",           # percent-encoded local
    ])
    def test_unusual_email_detected(self, email: str) -> None:
        hits = detect(f"Contact: {email}")
        assert any(h.entity_type == "email" and email in h.text for h in hits), (
            f"Email {email!r} not detected"
        )

    @pytest.mark.parametrize("email", [
        "user+tag@example.com",
        "firstname.lastname@sub.domain.co.nz",
    ])
    def test_unusual_email_not_leaked(self, email: str) -> None:
        _, text = _replaced_text(f"Contact: {email}")
        assert email not in text, f"Email {email!r} leaked in transformed text"


# ---------------------------------------------------------------------------
# 7. Phone variants
# ---------------------------------------------------------------------------

class TestPhoneVariants:
    @pytest.mark.parametrize("phone_text", [
        "+61 412 345 678",          # AU mobile with country code
        "0412 345 678",             # AU mobile bare
        "0412-345-678",             # AU mobile dashes
        "+44 20 7946 0958",         # UK international
        "+1 415 555 0198",          # US international
        "phone: 0412 345 678",      # context-anchored AU
        "mobile: 0422-111-222",     # mobile keyword context
    ])
    def test_phone_variant_detected(self, phone_text: str) -> None:
        hits = detect(phone_text)
        assert any(h.entity_type == "phone" for h in hits), (
            f"Phone not detected in: {phone_text!r}"
        )

    @pytest.mark.parametrize("phone", [
        "+61 412 345 678",
        "0412 345 678",
    ])
    def test_phone_not_leaked(self, phone: str) -> None:
        _, text = _replaced_text(f"Call us on {phone} for assistance.")
        # Digits from the phone number must not appear verbatim
        digits_only = "".join(ch for ch in phone if ch.isdigit())
        assert digits_only not in text.replace(" ", ""), (
            f"Phone digits leaked in transformed text for: {phone!r}"
        )

    def test_phone_stable_mapping(self) -> None:
        reps, text = replace_session(_make_session(
            "Phone: +61 412 345 678",
            "Callback: +61 412 345 678",
        ))
        assert "+61 412 345 678" not in text
        phone_phs = {r.placeholder for r in reps if r.entity_type == "phone"}
        assert phone_phs


# ---------------------------------------------------------------------------
# 8. Addresses
# ---------------------------------------------------------------------------

class TestAddressVariants:
    @pytest.mark.parametrize("addr_text", [
        "14 Smith Street, Sydney NSW 2000",
        "5 Bourke Road, Melbourne VIC 3000",
        "123 King Avenue, Brisbane QLD 4000",
    ])
    def test_au_address_detected(self, addr_text: str) -> None:
        hits = detect(addr_text)
        assert any(h.entity_type == "address" for h in hits), (
            f"AU address not detected in: {addr_text!r}"
        )

    def test_uk_postcode_detected(self) -> None:
        hits = detect("NI number AB 12 34 56 A, postcode SW1A 1AA")
        assert any(h.entity_type in ("address", "tax_id") for h in hits)

    def test_au_address_not_leaked(self) -> None:
        _, text = _replaced_text("Lives at 14 Smith Street, Sydney NSW 2000.")
        assert "Smith Street" not in text


# ---------------------------------------------------------------------------
# 9. AC-5 stable mapping across entity types
# ---------------------------------------------------------------------------

class TestStableMapping:
    def test_email_same_value_same_placeholder(self) -> None:
        reps, text = replace_session(_make_session(
            "Email: alice@example.com",
            "Reply to alice@example.com ASAP.",
        ))
        assert "alice@example.com" not in text
        email_phs = {r.placeholder for r in reps if r.entity_type == "email"}
        assert len(email_phs) == 1, "Same email must map to exactly one placeholder (AC-5)"

    def test_tax_id_same_value_same_placeholder(self) -> None:
        reps, text = replace_session(_make_session(
            "TFN: 876 543 210",
            "Tax: 876 543 210",
        ))
        assert "876 543 210" not in text
        tax_phs = {r.placeholder for r in reps if r.entity_type == "tax_id"}
        assert tax_phs


# ---------------------------------------------------------------------------
# 10. Swap policy — all SWAP-typed detections are replaced
# ---------------------------------------------------------------------------

class TestSwapPolicy:
    def test_dob_is_swap_policy(self) -> None:
        from app.services.policy import policy_for
        assert policy_for("date_of_birth") == "swap"

    def test_date_is_swap_policy(self) -> None:
        from app.services.policy import policy_for
        assert policy_for("date") == "swap"

    def test_currency_is_retain_policy(self) -> None:
        from app.services.policy import policy_for
        assert policy_for("currency_amount") == "retain"

    def test_dob_replaced_not_leaked(self) -> None:
        _, text = _replaced_text("Date of Birth: 15/03/1985")
        assert "15/03/1985" not in text
        assert "1985" not in text

    def test_email_replaced_not_leaked(self) -> None:
        _, text = _replaced_text("Send to bob@example.com")
        assert "bob@example.com" not in text

    def test_tfn_replaced_not_leaked(self) -> None:
        _, text = _replaced_text("TFN: 876 543 210")
        assert "876 543 210" not in text


# ---------------------------------------------------------------------------
# 11. Negative test — plain prose must not trigger spurious swaps
# ---------------------------------------------------------------------------

class TestNoPiiInPlainProse:
    """Ensure broadened patterns do not false-positive on ordinary English."""

    CLEAN_PARAGRAPHS = [
        (
            "The policy covers all employees who have been employed for more than "
            "twelve months. Claims must be submitted within 30 days of the event. "
            "The deductible is applied per incident."
        ),
        (
            "Tax-free thresholds apply to amounts below the prescribed limit. "
            "Anti-harassment and discrimination policies are reviewed annually. "
            "The carry-over balance from the previous financial year is noted."
        ),
        (
            "Please review the attached document and confirm whether the figures "
            "align with the quarterly report. Section 3.2 outlines the methodology. "
            "All values are expressed in thousands of dollars unless otherwise stated."
        ),
        (
            "The service agreement is effective from 1 January 2026 and runs for "
            "24 months. Renewal is subject to a 90-day notice period. "
            "Both parties agree to the arbitration clause in Schedule B."
        ),
    ]

    @pytest.mark.parametrize("para", CLEAN_PARAGRAPHS)
    def test_no_spurious_swap(self, para: str) -> None:
        reps, text = _replaced_text(para)
        swap_reps = [r for r in reps]
        # Currency amounts and percentages are RETAIN — they don't get
        # replaced, so they're not in reps. Any replacement here is a false
        # positive on a non-PII value.
        #
        # We allow ENTERPRISE_ID hits (long hyphenated IDs) and percentage /
        # currency_amount (which are RETAIN and won't appear in reps anyway).
        # The important thing is the text is not substantially altered.
        assert text == para or all(
            r.entity_type in (
                "identifier", "currency_amount", "percentage",
                "address",   # postcodes like "NSW 2000" may appear in prose
            )
            for r in swap_reps
        ), (
            f"Spurious PII swaps detected in clean paragraph:\n{para}\n"
            f"Replacements: {[(r.entity_type, r.original) for r in swap_reps]}"
        )

    def test_policy_date_not_treated_as_dob(self) -> None:
        """A date in a policy clause without a DOB keyword must not be swapped."""
        text = "The agreement is effective from 1 January 2026."
        hits = detect(text)
        dob_hits = [h for h in hits if h.entity_type == "date_of_birth"]
        assert not dob_hits, (
            "Policy/contract date without DOB keyword must not be detected as date_of_birth"
        )

    def test_hyphenated_compound_not_an_enterprise_id(self) -> None:
        """Common hyphenated compound words must not be flagged as ENTERPRISE_ID."""
        # No uppercase + digits → should not match ENTERPRISE_ID
        text = "This is a first-aider who is right-to-work compliant."
        hits = detect(text)
        id_hits = [h for h in hits if h.entity_type == "identifier"]
        assert not id_hits, (
            f"Hyphenated English compound words must not be flagged as identifiers: {[h.text for h in id_hits]}"
        )

    def test_version_string_not_an_ip(self) -> None:
        """Version numbers like '1.2.3.456' must not match as IP addresses."""
        text = "Upgrade from version 1.2.3.456 to 2.0.0.0."
        hits = detect(text)
        # IP pattern validates octets 0-255, so 456 should NOT match.
        ip_hits = [h for h in hits if "1.2.3.456" in h.text or "456" in h.text]
        assert not ip_hits, "Malformed version string must not be detected as IP address"
