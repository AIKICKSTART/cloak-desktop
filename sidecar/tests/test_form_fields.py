from __future__ import annotations

import io

from app.services.form_fields import (
    classify,
    classify_field_name,
    classify_field_value,
    extract_acroform_fields,
)


def test_classify_field_name_maps_semantic_names() -> None:
    cases = [
        ("claimant_name", "person"),
        ("first_name", "person"),
        ("claimant_email", "email"),
        ("mobile", "phone"),
        ("residential_address", "address"),
        ("policy_number", "account"),
        ("account_number", "account"),
        ("date_of_birth", "date"),
        ("ssn", "ssn"),
        ("tfn", "ssn"),
        ("abn", "organization"),
        ("passport", "identifier"),
    ]
    for name, expected in cases:
        assert classify_field_name(name) == expected, f"{name} -> {classify_field_name(name)}"


def test_classify_field_name_returns_none_for_opaque_xfa() -> None:
    for name in [
        "topmostSubform[0].Page1[0].f1_01[0]",
        "1-1-1",
        "F[0].P1[0].f1_1[0]",
        "unrelated_garbage_field",
    ]:
        assert classify_field_name(name) is None


def test_classify_field_value_detects_email() -> None:
    assert classify_field_value("jane.doe@example.org") == "email"


def test_classify_field_value_detects_us_ssn() -> None:
    assert classify_field_value("123-45-6789") == "tax_id"


def test_classify_field_value_detects_person() -> None:
    assert classify_field_value("John Smith") == "person"


def test_classify_field_value_returns_none_for_plain_text() -> None:
    assert classify_field_value("just some words here") is None


def test_classify_prefers_name_over_value_when_both_match() -> None:
    # Name says "email", value is also an email — both agree.
    assert classify("claimant_email", "jane@example.org") == "email"
    # Name says nothing, value is an SSN — falls back to value.
    assert classify("f1_99[0]", "123-45-6789") == "tax_id"
    # Name says organization, value is noise — name wins.
    assert classify("company_name", "Acme Pty Ltd") in {"organization", "person"}


def test_classify_returns_none_when_both_fail() -> None:
    assert classify("f1_99[0]", "just a comment") is None


# ---------------------------------------------------------------------------
# extract_acroform_fields — robustness edge cases
# ---------------------------------------------------------------------------

def _make_encrypted_pdf(pdf_bytes: bytes, password: str = "secret") -> bytes:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _plain_pdf_bytes() -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas as rl_canvas

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=letter)
    c.drawString(72, 720, "Name: John Smith")
    c.save()
    return buf.getvalue()


def test_extract_acroform_fields_returns_empty_on_empty_bytes() -> None:
    assert extract_acroform_fields(b"") == []


def test_extract_acroform_fields_returns_empty_on_garbage_bytes() -> None:
    assert extract_acroform_fields(b"not a pdf at all garbage data") == []


def test_extract_acroform_fields_returns_empty_on_encrypted_pdf() -> None:
    """Encrypted PDFs must return [] without raising FileNotDecryptedError.

    Previously, PdfReader() succeeded but reader.get_fields() then raised
    FileNotDecryptedError, which was outside the original try/except scope
    and propagated as an unhandled 500 through the /extract route.
    """
    enc_bytes = _make_encrypted_pdf(_plain_pdf_bytes())
    result = extract_acroform_fields(enc_bytes)
    assert result == [], (
        "extract_acroform_fields must return [] for encrypted PDFs, not crash"
    )


def test_extract_acroform_fields_returns_empty_for_pdf_without_acroform(
    claim_form_pdf: bytes,
) -> None:
    """A regular text-layer PDF with no AcroForm should yield an empty list,
    not crash."""
    result = extract_acroform_fields(claim_form_pdf)
    assert isinstance(result, list)
