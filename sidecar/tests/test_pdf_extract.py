from __future__ import annotations

import io

import pytest

from app.services.pdf_extract import ExtractionFailed, extract


def _make_encrypted_pdf(pdf_bytes: bytes, password: str = "secret") -> bytes:
    """Return a password-encrypted copy of the given PDF bytes."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_extract_returns_non_empty_segments(claim_form_pdf: bytes) -> None:
    segments, _ = extract(claim_form_pdf)
    assert len(segments) > 0, "Extraction should return at least one segment"


def test_extract_preserves_claimant_name(claim_form_pdf: bytes, pii) -> None:  # type: ignore[no-untyped-def]
    segments, _ = extract(claim_form_pdf)
    joined = "\n".join(s.text for s in segments)
    assert pii.person in joined


def test_extract_preserves_account_number(claim_form_pdf: bytes, pii) -> None:  # type: ignore[no-untyped-def]
    segments, _ = extract(claim_form_pdf)
    joined = "\n".join(s.text for s in segments)
    assert pii.account in joined


def test_segment_ids_are_unique(claim_form_pdf: bytes) -> None:
    segments, _ = extract(claim_form_pdf)
    ids = [s.segment_id for s in segments]
    assert len(ids) == len(set(ids))


def test_segment_type_is_valid_enum(claim_form_pdf: bytes) -> None:
    valid = {"paragraph", "heading", "table_row", "list_item"}
    segments, _ = extract(claim_form_pdf)
    assert all(s.type in valid for s in segments)


def test_extract_raises_on_empty_input() -> None:
    with pytest.raises(ExtractionFailed):
        extract(b"")


def test_text_layer_pdf_returns_empty_ocr_lines(claim_form_pdf: bytes) -> None:
    """Text-layer PDFs should not trigger OCR; ocr_lines must be empty."""
    _, ocr_lines = extract(claim_form_pdf)
    assert ocr_lines == []


def test_extract_raises_on_encrypted_pdf_with_clear_message(
    claim_form_pdf: bytes,
) -> None:
    """Encrypted PDFs must raise ExtractionFailed with a user-readable message
    rather than surfacing an internal library error."""
    enc_bytes = _make_encrypted_pdf(claim_form_pdf)
    with pytest.raises(ExtractionFailed) as exc_info:
        extract(enc_bytes)
    msg = str(exc_info.value).lower()
    assert "password" in msg or "encrypt" in msg, (
        f"Error message should mention 'password' or 'encrypted', got: {exc_info.value!r}"
    )


def test_extract_raises_on_garbage_bytes() -> None:
    """Garbage input (not a PDF at all) must raise ExtractionFailed, not crash."""
    with pytest.raises(ExtractionFailed):
        extract(b"this is not a PDF at all " * 20)


def test_extract_raises_on_truncated_pdf() -> None:
    """A truncated/corrupt PDF header must raise ExtractionFailed cleanly."""
    truncated = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>"
    with pytest.raises(ExtractionFailed):
        extract(truncated)


def test_extract_all_pages_covered(claim_form_pdf: bytes) -> None:
    """Every page in a multi-page PDF must contribute segments (no silent drops)."""
    import pymupdf

    # Build a 3-page PDF with distinct content on each page.
    doc = pymupdf.open()
    for i in range(3):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"Page {i + 1}: contains SSN 111-22-{3000 + i} and name Person{i + 1}",
        )
    pdf_bytes = doc.tobytes()
    doc.close()

    segments, _ = extract(pdf_bytes)
    covered_pages = {int(s.segment_id.split("_")[1]) for s in segments}
    assert covered_pages == {1, 2, 3}, (
        f"Expected segments from all 3 pages; got pages: {sorted(covered_pages)}"
    )
