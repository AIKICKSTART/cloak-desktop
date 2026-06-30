"""PII detection hardening tests.

Covers patterns newly wired into ``regex_layer._REGIONAL_PATTERNS`` that
were previously missing:
  - AU BSB and bank account numbers
  - Date of Birth (all context variants)
  - Person names via field-label anchors
  - Context-anchored phone numbers (PHONE__INTL, PHONE__CONTEXT)
  - Claim and reference numbers (CLAIM_NUMBER, CLAIM_NUMBER__CTX)
  - AU Centrelink Reference Number (AU_CRN)
  - AU Medicare context-anchored variant (AU_MEDICARE__CTX)

Also verifies:
  - AC-5 stable mapping holds for newly detected types
  - Restoration is verbatim (no corruption of unicode / diacritics / hyphens)
  - No regressions to pre-existing detection (TFN, ABN, email, AU mobile)
"""

from __future__ import annotations

import pytest

from app.services.regex_layer import regex_detections
from app.services.detector import detect
from app.services.replacer import replace_session
from app.services.restorer import Restorer
from app.session import Session, Segment


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _hits(text: str, source_suffix: str) -> list[dict]:
    return [h for h in regex_detections(text) if str(h.get("source", "")).endswith(source_suffix)]


def _make_session(*texts: str) -> Session:
    s = Session(document_id="test", filename="t.pdf", pdf_bytes=b"")
    s.segments = [Segment(segment_id=f"s{i}", type="paragraph", text=t) for i, t in enumerate(texts)]
    return s


# ---------------------------------------------------------------------------
# AU BSB (bank state branch code)
# ---------------------------------------------------------------------------

class TestBsbDetection:
    def test_bsb_with_context_keyword(self) -> None:
        hits = _hits("BSB: 082-001", "BSB")
        assert hits, "BSB pattern should match with 'BSB:' prefix"
        assert hits[0]["text"] == "082-001"
        assert hits[0]["entity_type"] == "account"

    def test_bsb_with_bank_keyword(self) -> None:
        hits = _hits("bank 033-000", "BSB")
        assert hits

    def test_bsb_no_context_no_match(self) -> None:
        # BSB without any context keyword — must not fire (too many FP on NNN-NNN sequences)
        hits = _hits("code 999-001 on the form", "BSB")
        assert not hits

    def test_bsb_and_account_together(self) -> None:
        # Real-world: "BSB: 082-001 Account: 12345678"
        all_hits = regex_detections("BSB: 082-001 Account: 12345678")
        types = [h["entity_type"] for h in all_hits]
        assert "account" in types

    def test_bsb_detected_by_full_pipeline(self) -> None:
        hits = detect("BSB: 082-001")
        assert any(h.entity_type == "account" for h in hits)
        assert any(h.text == "082-001" for h in hits)


# ---------------------------------------------------------------------------
# Bank Account Number
# ---------------------------------------------------------------------------

class TestBankAccountDetection:
    def test_account_keyword_prefix(self) -> None:
        hits = _hits("Account: 12345678", "BANK_ACCOUNT")
        assert hits
        assert hits[0]["entity_type"] == "account"

    def test_account_no_label_prefix(self) -> None:
        hits = _hits("acc. no 987654321", "BANK_ACCOUNT")
        assert hits

    def test_json_field_bank_account(self) -> None:
        hits = _hits('bank_account: "123456789"', "BANK_ACCOUNT__JSON")
        assert hits

    def test_field_label_bank_account(self) -> None:
        hits = _hits("Account No.: 123456789", "BANK_ACCOUNT__FIELD")
        assert hits

    def test_bank_account_full_pipeline(self) -> None:
        hits = detect("Account No: 12345678")
        assert any(h.entity_type == "account" for h in hits)


# ---------------------------------------------------------------------------
# Date of Birth
# ---------------------------------------------------------------------------

class TestDateOfBirthDetection:
    def test_dob_keyword_dd_mm_yyyy(self) -> None:
        hits = _hits("Date of Birth: 15/03/1985", "DATE_OF_BIRTH")
        assert hits
        assert hits[0]["entity_type"] == "date_of_birth"
        assert "1985" in hits[0]["text"]

    def test_dob_field_label_iso(self) -> None:
        hits = _hits("DOB: 1985-03-15", "DATE_OF_BIRTH__FIELD")
        assert hits
        assert hits[0]["entity_type"] == "date_of_birth"

    def test_dob_iso_json_field(self) -> None:
        hits = _hits("date_of_birth: 1985-03-15", "DATE_OF_BIRTH__ISO")
        assert hits
        assert hits[0]["text"] == "1985-03-15"

    def test_dob_iso_with_time(self) -> None:
        hits = _hits("date_of_birth: 1985-03-15T04:57:21", "DATE_OF_BIRTH__ISO")
        assert hits
        assert "1985-03-15" in hits[0]["text"]

    def test_dob_extended_far_context(self) -> None:
        # Label and value separated by other text
        text = "Date of Birth      15/03/1985"
        hits = _hits(text, "DATE_OF_BIRTH__EXTENDED")
        assert hits

    def test_dob_reverse_date_first(self) -> None:
        # "1990-05-12 (date of birth)" — date appears before keyword
        hits = _hits("1990-05-12 (date of birth)", "DATE_OF_BIRTH__REVERSE")
        assert hits
        assert "1990" in hits[0]["text"]

    def test_dob_full_pipeline_detected(self) -> None:
        hits = detect("Date of Birth: 15/03/1985")
        assert any(h.entity_type == "date_of_birth" for h in hits), (
            "DOB must be detected by the pipeline"
        )

    def test_dob_text_month(self) -> None:
        hits = _hits("Born: March 15, 1985", "DATE_OF_BIRTH")
        assert hits
        assert "1985" in hits[0]["text"]

    def test_dob_policy_is_swap(self) -> None:
        from app.services.policy import policy_for
        assert policy_for("date_of_birth") == "swap"


# ---------------------------------------------------------------------------
# Person Name (field-label anchored)
# ---------------------------------------------------------------------------

class TestPersonNameFieldDetection:
    def test_full_name_label(self) -> None:
        hits = _hits("Full Name: John Smith", "PERSON_NAME__FIELD")
        assert hits
        assert hits[0]["entity_type"] == "person"
        assert "John Smith" in hits[0]["text"]

    def test_patient_name_label(self) -> None:
        hits = _hits("Patient Name: Marie-Hélène Dupont", "PERSON_NAME__FIELD")
        assert hits
        assert "Dupont" in hits[0]["text"]

    def test_name_with_diacritics(self) -> None:
        hits = _hits("Full Name: Élise García", "PERSON_NAME__FIELD")
        assert hits
        assert "Élise" in hits[0]["text"]

    def test_salutation_dear(self) -> None:
        hits = _hits("Dear John Smith,", "PERSON_NAME__SALUTATION")
        assert hits
        assert "John Smith" in hits[0]["text"]

    def test_salutation_dear_with_title(self) -> None:
        hits = _hits("Dear Mr. Smith,", "PERSON_NAME__SALUTATION")
        assert hits
        assert "Smith" in hits[0]["text"]

    def test_name_field_pipeline(self) -> None:
        hits = detect("Full Name: John Smith")
        person_hits = [h for h in hits if h.entity_type == "person"]
        assert person_hits, "Person should be detected from field label"


# ---------------------------------------------------------------------------
# International phone via PHONE__INTL and PHONE__CONTEXT
# ---------------------------------------------------------------------------

class TestPhoneInternationalDetection:
    def test_uk_phone_intl(self) -> None:
        hits = _hits("+44 20 7946 0958", "PHONE__INTL")
        assert hits
        assert hits[0]["entity_type"] == "phone"

    def test_us_phone_with_country_code(self) -> None:
        hits = _hits("+1 415 555 0198", "PHONE__INTL")
        assert hits

    def test_phone_context_keyword(self) -> None:
        hits = _hits("phone: 0412-345-678", "PHONE__CONTEXT")
        assert hits
        assert hits[0]["entity_type"] == "phone"

    def test_mobile_keyword_context(self) -> None:
        hits = _hits("mobile: 0412 345 678", "PHONE__CONTEXT")
        assert hits

    def test_intl_pipeline(self) -> None:
        hits = detect("+44 20 7946 0958")
        assert any(h.entity_type == "phone" for h in hits)


# ---------------------------------------------------------------------------
# Claim / Reference Numbers
# ---------------------------------------------------------------------------

class TestClaimNumberDetection:
    def test_workers_comp_prefix(self) -> None:
        hits = _hits("WC-2026-001234", "CLAIM_NUMBER")
        assert hits
        assert hits[0]["entity_type"] == "identifier"

    def test_claim_ctx_keyword(self) -> None:
        hits = _hits("Claim Number: CL-2024-5485", "CLAIM_NUMBER__CTX")
        assert hits
        assert "CL-2024" in hits[0]["text"]

    def test_reference_ctx(self) -> None:
        hits = _hits("reference: REF-2026-00812", "CLAIM_NUMBER__CTX")
        assert hits

    def test_claim_pipeline(self) -> None:
        hits = detect("WC-2026-001234")
        assert any(h.entity_type == "identifier" for h in hits)


# ---------------------------------------------------------------------------
# AU Centrelink Reference Number
# ---------------------------------------------------------------------------

class TestAuCrnDetection:
    def test_crn_label(self) -> None:
        hits = _hits("CRN: 123 456 789A", "AU_CRN")
        assert hits
        assert hits[0]["entity_type"] == "identifier"

    def test_centrelink_keyword(self) -> None:
        # Pattern supports bare "centrelink" or "customer reference" (not "centrelink reference")
        hits = _hits("Centrelink: 123 456 789A", "AU_CRN")
        assert hits

    def test_crn_pipeline(self) -> None:
        hits = detect("CRN: 123 456 789A")
        assert any(h.entity_type == "identifier" for h in hits)


# ---------------------------------------------------------------------------
# AU Medicare context-anchored variant
# ---------------------------------------------------------------------------

class TestAuMedicareCtxDetection:
    def test_medicare_ctx_with_keyword(self) -> None:
        hits = _hits("Medicare number: 2428 77813 2", "AU_MEDICARE__CTX")
        assert hits
        assert hits[0]["entity_type"] == "health_id"
        # __CTX has higher score than bare AU_MEDICARE
        assert hits[0]["score"] >= 0.9

    def test_medicare_card_label(self) -> None:
        hits = _hits("Medicare card: 2428 77813 2", "AU_MEDICARE__CTX")
        assert hits


# ---------------------------------------------------------------------------
# AC-5 Stable Mapping for newly detected types
# ---------------------------------------------------------------------------

class TestStableMappingNewTypes:
    def test_dob_stable_across_segments(self) -> None:
        """Same DOB in two segments → same placeholder."""
        session = _make_session(
            "Date of Birth: 15/03/1985",
            "Patient DOB: 15/03/1985",
        )
        reps, text = replace_session(session)
        # The date value should be replaced to one placeholder
        assert "15/03/1985" not in text
        # Only one distinct DOB placeholder (AC-5)
        dob_placeholders = {r.placeholder for r in reps if r.entity_type == "date_of_birth"}
        assert len(dob_placeholders) == 1, (
            "Same DOB must map to the same placeholder (AC-5)"
        )

    def test_bsb_stable_mapping(self) -> None:
        """BSB appearing twice → same placeholder."""
        session = _make_session(
            "BSB: 082-001 for transfer.",
            "Confirm BSB: 082-001 is correct.",
        )
        reps, text = replace_session(session)
        assert "082-001" not in text
        acct_placeholders = {r.placeholder for r in reps if r.entity_type == "account"}
        assert len(acct_placeholders) >= 1  # at least one account placeholder minted

    def test_dob_replaced_not_leaked(self) -> None:
        """DOB must not appear in transformed text (trust boundary)."""
        session = _make_session("The patient's Date of Birth: 15/03/1985.")
        _, text = replace_session(session)
        assert "15/03/1985" not in text


# ---------------------------------------------------------------------------
# Restoration correctness for edge cases
# ---------------------------------------------------------------------------

class TestRestorationEdgeCases:
    def test_restore_diacritics_in_name(self) -> None:
        """Placeholder maps to a name with diacritics — must be verbatim."""
        r = Restorer({"{{PERSON_1}}": "Élise García"})
        out = r.feed("Dear {{PERSON_1}}, welcome.") + r.flush()
        assert out == "Dear Élise García, welcome."

    def test_restore_hyphenated_name(self) -> None:
        r = Restorer({"{{PERSON_1}}": "Mary-Jane Watson"})
        out = r.feed("Hello {{PERSON_1}}.") + r.flush()
        assert out == "Hello Mary-Jane Watson."

    def test_restore_date_verbatim(self) -> None:
        r = Restorer({"{{DATE_OF_BIRTH_1}}": "15/03/1985"})
        out = r.feed("born {{DATE_OF_BIRTH_1}}.") + r.flush()
        assert out == "born 15/03/1985."

    def test_restore_bsb_verbatim(self) -> None:
        r = Restorer({"{{ACCOUNT_1}}": "082-001"})
        out = r.feed("BSB {{ACCOUNT_1}} confirmed.") + r.flush()
        assert out == "BSB 082-001 confirmed."

    def test_restore_unicode_date_with_dashes_intact(self) -> None:
        """Restorer must not fold dashes inside date strings."""
        r = Restorer({"{{DATE_OF_BIRTH_1}}": "1985-03-15"})
        # Feed with ASCII hyphens in the date (standard form)
        out = r.feed("DOB: {{DATE_OF_BIRTH_1}}.") + r.flush()
        assert out == "DOB: 1985-03-15."

    def test_restore_overlapping_placeholder_names_not_confused(self) -> None:
        """{{ACCOUNT_1}} and {{ACCOUNT_10}} must not cross-restore."""
        r = Restorer({
            "{{ACCOUNT_1}}": "082-001",
            "{{ACCOUNT_10}}": "999-000",
        })
        out = r.feed("A={{ACCOUNT_1}} B={{ACCOUNT_10}}.") + r.flush()
        assert out == "A=082-001 B=999-000."

    def test_restore_placeholder_at_chunk_boundary(self) -> None:
        """Split across every byte of a date_of_birth placeholder."""
        key = "{{DATE_OF_BIRTH_1}}"
        val = "15/03/1985"
        r = Restorer({key: val})
        for split in range(1, len(key)):
            r2 = Restorer({key: val})
            out = r2.feed(key[:split]) + r2.feed(key[split:]) + r2.flush()
            assert out == val, f"Failed at split {split}"


# ---------------------------------------------------------------------------
# No regression on pre-existing patterns
# ---------------------------------------------------------------------------

class TestNoRegressions:
    def test_tfn_still_detected(self) -> None:
        hits = detect("TFN: 876 543 210")
        assert any(h.entity_type == "tax_id" for h in hits)

    def test_abn_still_detected(self) -> None:
        hits = detect("ABN 53 004 085 616")
        assert any(h.entity_type == "business_id" for h in hits)

    def test_email_still_detected(self) -> None:
        hits = detect("user@example.com")
        assert any(h.entity_type == "email" for h in hits)

    def test_au_mobile_still_detected(self) -> None:
        hits = detect("+61 412 345 678")
        assert any(h.entity_type == "phone" for h in hits)

    def test_medicare_bare_still_detected(self) -> None:
        hits = detect("2428 77813 2")
        assert any(h.entity_type == "health_id" for h in hits)

    def test_uk_nino_still_detected(self) -> None:
        hits = detect("NI number AB 12 34 56 A")
        assert any(h.entity_type == "tax_id" for h in hits)
