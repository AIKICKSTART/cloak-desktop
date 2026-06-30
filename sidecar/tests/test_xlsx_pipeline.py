"""End-to-end XLSX pipeline test: extract → replace → render.

Mirrors ``test_docx_pipeline.py`` but for openpyxl-backed workbooks.
Verifies originals are stripped from cell values and at least one
placeholder appears in the rendered output.
"""

from __future__ import annotations

import io
import re

from openpyxl import load_workbook

from app.services import format_adapter
from app.services.replacer import replace_session
from app.services.variant_renderer import build_mapping
from app.services.xlsx_extract import extract as xlsx_extract_fn
from app.services.xlsx_renderer import render as render_xlsx
from app.session import Session


def _xlsx_text(xlsx_bytes: bytes) -> str:
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    parts: list[str] = []
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    parts.append(str(cell.value))
    return "\n".join(parts)


def test_xlsx_extract_returns_cell_segments(
    claim_form_xlsx: bytes, pii,  # type: ignore[no-untyped-def]
) -> None:
    segments = xlsx_extract_fn(claim_form_xlsx)
    joined = "\n".join(s.text for s in segments)
    for value in pii.all_values():
        assert value in joined, f"missing from extract: {value}"


def test_xlsx_pipeline_round_trip_removes_originals(
    claim_form_xlsx: bytes, pii,  # type: ignore[no-untyped-def]
) -> None:
    session = Session(
        document_id="doc_xlsx",
        filename="claim.xlsx",
        pdf_bytes=claim_form_xlsx,
        source_format="xlsx",
    )
    session.segments, session.ocr_lines = format_adapter.extract(session)
    replace_session(session)
    mapping = build_mapping(session, variant="transformed")
    out = format_adapter.render_variant(session, mapping, variant="transformed")

    rendered = _xlsx_text(out)
    for value in pii.all_values():
        assert value not in rendered, f"leaked into transformed XLSX: {value}"
    assert re.search(r"\{\{[A-Z_]+_\d+\}\}", rendered), "no placeholder emitted"


def test_xlsx_renderer_replaces_numeric_identifier_cells() -> None:
    wb = load_workbook(io.BytesIO(_make_numeric_identifier_workbook()))
    assert wb.active["A2"].value == 1234567890

    out = render_xlsx(
        _make_numeric_identifier_workbook(),
        {"1234567890": "{{ACCOUNT_1}}"},
        variant="transformed",
    )

    rendered = _xlsx_text(out)
    assert "1234567890" not in rendered
    assert "{{ACCOUNT_1}}" in rendered


def test_xlsx_renderer_preserves_boundary_labels() -> None:
    out = render_xlsx(
        _make_boundary_label_workbook(),
        {"WA": "Unit 80 211 Jamie Roadside", "Maya Chen": "Avery Stone"},
        variant="synthesized",
    )

    wb = load_workbook(io.BytesIO(out))
    ws = wb.active
    assert ws["A2"].value == "SWAP"
    assert ws["B2"].value == "Avery Stone"


def test_xlsx_renderer_preserves_generic_headers_but_replaces_values() -> None:
    out = render_xlsx(
        _make_styled_label_workbook(),
        {"Jan AUD": "Synthetic Person", "Maya Chen": "Avery Stone"},
        variant="synthesized",
    )

    wb = load_workbook(io.BytesIO(out))
    ws = wb.active
    assert ws["A1"].value == "Jan AUD"
    assert ws["A2"].value == "Avery Stone"


def test_xlsx_original_variant_returns_source_bytes(
    claim_form_xlsx: bytes,
) -> None:
    session = Session(
        document_id="doc_xlsx_orig",
        filename="claim.xlsx",
        pdf_bytes=claim_form_xlsx,
        source_format="xlsx",
    )
    out = format_adapter.render_variant(session, {}, variant="original")
    assert out == claim_form_xlsx


def test_xlsx_preview_mime_is_spreadsheet() -> None:
    assert format_adapter.preview_mime("xlsx") == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


# ---------------------------------------------------------------------------
# Edge-case robustness tests
# ---------------------------------------------------------------------------


def test_xlsx_extract_raises_on_empty_bytes() -> None:
    from app.services.xlsx_extract import XlsxExtractionFailed

    import pytest

    with pytest.raises(XlsxExtractionFailed, match="empty"):
        xlsx_extract_fn(b"")


def test_xlsx_extract_raises_on_garbage_bytes() -> None:
    from app.services.xlsx_extract import XlsxExtractionFailed

    import pytest

    with pytest.raises(XlsxExtractionFailed, match="could not open"):
        xlsx_extract_fn(b"not an xlsx file at all garbage data")


def test_xlsx_extract_raises_on_formula_only_workbook_with_no_cached_values() -> None:
    """A workbook whose cells are all formulas with no cached results (e.g. freshly
    authored without being opened in Excel) must raise XlsxExtractionFailed with a
    clear message directing the user to save in Excel first."""
    from openpyxl import Workbook

    from app.services.xlsx_extract import XlsxExtractionFailed

    import pytest

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "=1+1"
    ws["A2"] = "=NOW()"
    buf = io.BytesIO()
    wb.save(buf)
    formula_only = buf.getvalue()

    with pytest.raises(XlsxExtractionFailed) as exc_info:
        xlsx_extract_fn(formula_only)
    assert "formula" in str(exc_info.value).lower() or "readable" in str(exc_info.value).lower()


def test_xlsx_extract_reads_merged_cell_value() -> None:
    """Merged cells must not be silently dropped — the master cell value is extracted."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.merge_cells("A1:C1")
    ws["A1"] = "John Smith is the primary claimant"
    ws["A2"] = "Normal unmerged cell"
    buf = io.BytesIO()
    wb.save(buf)
    merged_xlsx = buf.getvalue()

    segments = xlsx_extract_fn(merged_xlsx)
    joined = "\n".join(s.text for s in segments)
    assert "John Smith" in joined, "Merged cell value should be extracted"
    assert "Normal unmerged cell" in joined


def test_xlsx_extract_handles_unicode_cell_values() -> None:
    """Non-ASCII and multi-byte characters must be extracted without error."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Naïve résumé — Müller"
    ws["A2"] = "中文内容"
    ws["A3"] = "Αθήνα"
    buf = io.BytesIO()
    wb.save(buf)
    unicode_xlsx = buf.getvalue()

    segments = xlsx_extract_fn(unicode_xlsx)
    joined = "\n".join(s.text for s in segments)
    assert "Müller" in joined
    assert "中文内容" in joined
    assert "Αθήνα" in joined


def test_xlsx_renderer_preserves_formula_cells() -> None:
    """Formula cells (starting with '=') must survive the render pass unchanged."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "John Smith"
    ws["A2"] = "=SUM(1,2)"
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    out = render_xlsx(xlsx_bytes, {"John Smith": "{{PERSON_1}}"}, variant="transformed")
    wb2 = load_workbook(io.BytesIO(out))
    ws2 = wb2.active
    assert ws2["A1"].value == "{{PERSON_1}}"
    assert ws2["A2"].value == "=SUM(1,2)", "Formula cell must not be modified"


def test_xlsx_renderer_does_not_crash_on_merged_cells() -> None:
    """Rendering a workbook with merged cells must not raise an exception."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.merge_cells("A1:C1")
    ws["A1"] = "John Smith merged header"
    ws["A2"] = "Normal cell"
    buf = io.BytesIO()
    wb.save(buf)
    merged_xlsx = buf.getvalue()

    out = render_xlsx(merged_xlsx, {"John Smith": "{{PERSON_1}}"}, variant="transformed")
    wb2 = load_workbook(io.BytesIO(out))
    ws2 = wb2.active
    assert "{{PERSON_1}}" in str(ws2["A1"].value)


def _make_numeric_identifier_workbook() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Accounts"
    ws["A1"] = "Account"
    ws["A2"] = 1234567890
    ws["B1"] = "Revenue"
    ws["B2"] = 4250000
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_boundary_label_workbook() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Policy"
    ws["A1"] = "Boundary Rule"
    ws["B1"] = "Name"
    ws["A2"] = "SWAP"
    ws["B2"] = "Maya Chen"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_styled_label_workbook() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Forecast"
    ws["A1"] = "Jan AUD"
    ws["A1"].font = Font(bold=True)
    ws["A1"].fill = PatternFill("solid", fgColor="0E0E10")
    ws["A2"] = "Maya Chen"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
