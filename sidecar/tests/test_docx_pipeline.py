"""End-to-end DOCX pipeline test: extract → replace → render.

Asserts:
  - Every PII original from the fixture appears in extracted segments.
  - After ``render(transformed)`` no original survives in the mutated
    bytes (parsed back via python-docx for verification).
  - At least one ``{{TYPE_N}}`` placeholder is present in the output.
  - ``original`` variant returns the source bytes unchanged.
"""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from docx import Document

from app.services import format_adapter
from app.services.docx_extract import DocxExtractionFailed, extract as docx_extract_fn
from app.services.replacer import replace_session
from app.services.variant_renderer import build_mapping
from app.session import Session


def _docx_text(docx_bytes: bytes) -> str:
    doc = Document(io.BytesIO(docx_bytes))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_docx_extract_returns_segments(claim_form_docx: bytes, pii) -> None:  # type: ignore[no-untyped-def]
    segments = docx_extract_fn(claim_form_docx)
    joined = "\n".join(s.text for s in segments)
    for value in pii.all_values():
        assert value in joined, f"missing from extract: {value}"


def test_docx_pipeline_round_trip_removes_originals(
    claim_form_docx: bytes, pii,  # type: ignore[no-untyped-def]
) -> None:
    session = Session(
        document_id="doc_docx",
        filename="claim.docx",
        pdf_bytes=claim_form_docx,
        source_format="docx",
    )
    session.segments, session.ocr_lines = format_adapter.extract(session)
    replace_session(session)
    mapping = build_mapping(session, variant="transformed")
    out = format_adapter.render_variant(session, mapping, variant="transformed")

    rendered = _docx_text(out)
    for value in pii.all_values():
        assert value not in rendered, f"leaked into transformed DOCX: {value}"
    assert re.search(r"\{\{[A-Z_]+_\d+\}\}", rendered), "no placeholder emitted"


def test_docx_original_variant_returns_source_bytes(
    claim_form_docx: bytes,
) -> None:
    session = Session(
        document_id="doc_docx_orig",
        filename="claim.docx",
        pdf_bytes=claim_form_docx,
        source_format="docx",
    )
    out = format_adapter.render_variant(session, {}, variant="original")
    assert out == claim_form_docx


def test_docx_preview_mime_is_office_doc() -> None:
    assert format_adapter.preview_mime("docx") == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


# --- robustness: malformed / empty input must fail cleanly, never crash ---
# Parity with the pdf_extract / xlsx_extract hardening — any document put
# through the pipeline raises DocxExtractionFailed rather than propagating a
# raw library exception as a 500.


def test_docx_extract_raises_on_empty_bytes() -> None:
    with pytest.raises(DocxExtractionFailed):
        docx_extract_fn(b"")


def test_docx_extract_raises_on_garbage_bytes() -> None:
    with pytest.raises(DocxExtractionFailed):
        docx_extract_fn(b"this is not a docx, not even a zip")


def test_docx_extract_raises_on_zip_that_is_not_a_docx() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "not an office document")
    with pytest.raises(DocxExtractionFailed):
        docx_extract_fn(buf.getvalue())


def test_docx_extract_raises_on_docx_with_no_readable_text() -> None:
    buf = io.BytesIO()
    Document().save(buf)  # a valid but empty .docx — no paragraphs/tables
    with pytest.raises(DocxExtractionFailed, match="no readable text"):
        docx_extract_fn(buf.getvalue())
