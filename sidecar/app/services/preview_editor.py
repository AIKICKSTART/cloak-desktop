"""Save direct preview edits into protected workspace artifacts.

The preview surface can edit protected document variants, but it never mutates
the uploaded source file. Every save produces a new protected artifact, updates
the synthesized preview cache, and runs a trust-boundary check before writing.
"""

from __future__ import annotations

import io
import textwrap
from typing import Any

import pymupdf
from docx import Document
from openpyxl import load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter, quote_sheetname

from app.services import canvas_store, doc_authoring, format_adapter, variant_renderer
from app.services.llm_client import _enforce_trust_boundary
from app.services.phi_mapper import phi_map_session
from app.services.replacer import replace_session
from app.session import Session, store


class PreviewEditError(RuntimeError):
    """Raised when a preview edit cannot be saved."""


def save_xlsx_edit(
    document_id: str,
    *,
    sheets: list[dict[str, Any]],
    filename: str = "cloak_preview_edited_workbook.xlsx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="xlsx")
    if not sheets:
        raise PreviewEditError("No spreadsheet data supplied")
    text = doc_authoring.all_text_for_boundary_check(sheets=sheets)
    _assert_canvas_safe(text, session)
    try:
        blob = doc_authoring.sheets_to_xlsx_bytes(sheets)
    except doc_authoring.AuthoringError as exc:
        raise PreviewEditError(str(exc)) from exc
    session.rendered_variants["synthesized"] = blob
    return canvas_store.write(session.document_id, _safe_name(filename, ".xlsx"), blob)


def set_xlsx_cell(
    document_id: str,
    *,
    sheet_name: str,
    cell: str,
    value: Any,
    filename: str = "cloak_agent_edited_workbook.xlsx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="xlsx")
    wb = _load_synthesized_workbook(session)
    ws = _sheet(wb, sheet_name)
    ws[cell] = value
    return _save_xlsx_workbook(session, wb, filename)


def append_xlsx_row(
    document_id: str,
    *,
    sheet_name: str,
    values: list[Any],
    filename: str = "cloak_agent_edited_workbook.xlsx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="xlsx")
    if not values:
        raise PreviewEditError("No row values supplied")
    wb = _load_synthesized_workbook(session)
    ws = _sheet(wb, sheet_name)
    ws.append(values)
    return _save_xlsx_workbook(session, wb, filename)


def apply_xlsx_analysis_pack(
    document_id: str,
    *,
    sheet_name: str | None = None,
    filename: str = "cloak_agent_analysis_workbook.xlsx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="xlsx")
    wb = _load_synthesized_workbook(session)
    source = _sheet(wb, sheet_name) if sheet_name else wb.active
    analysis_title = _fresh_sheet_name(wb, "Agent Analysis")
    ws = wb.create_sheet(analysis_title)

    source_ref = quote_sheetname(source.title)
    ws["A1"] = "Cloak Agent Excel Analysis"
    ws["A2"] = "Synthesized-only workbook controls"
    ws["A4"] = "Source sheet"
    ws["B4"] = source.title
    ws["A5"] = "Rows"
    ws["B5"] = source.max_row
    ws["A6"] = "Columns"
    ws["B6"] = source.max_column
    ws["A8"] = "Column"
    ws["B8"] = "Total"
    ws["C8"] = "Average"
    ws["D8"] = "Maximum"
    ws["E8"] = "Check"

    numeric_columns = _numeric_columns(source)
    if not numeric_columns:
        numeric_columns = [min(2, max(1, source.max_column))]

    for offset, col_idx in enumerate(numeric_columns[:8], start=9):
        letter = get_column_letter(col_idx)
        header = source.cell(row=1, column=col_idx).value or letter
        data_range = f"{source_ref}!{letter}2:{letter}{max(source.max_row, 2)}"
        ws.cell(row=offset, column=1, value=str(header))
        ws.cell(row=offset, column=2, value=f"=SUM({data_range})")
        ws.cell(row=offset, column=3, value=f"=AVERAGE({data_range})")
        ws.cell(row=offset, column=4, value=f"=MAX({data_range})")
        ws.cell(row=offset, column=5, value="Synthetic source")

    last_row = 8 + max(1, min(len(numeric_columns), 8))
    for row in ws.iter_rows(min_row=1, max_row=last_row, max_col=5):
        for cell in row:
            cell.alignment = Alignment(vertical="top")
    for cell in ws[8]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3B70")
    ws["A1"].font = Font(bold=True, size=15, color="1F3B70")
    ws["A2"].font = Font(italic=True, color="5B6675")
    ws.freeze_panes = "A9"
    ws.auto_filter.ref = f"A8:E{last_row}"
    ws.conditional_formatting.add(
        f"B9:D{last_row}",
        ColorScaleRule(start_type="min", start_color="E8F5FF", end_type="max", end_color="00A7B5"),
    )

    if last_row >= 9:
        chart = BarChart()
        chart.title = "Agent totals by synthesized column"
        chart.y_axis.title = "Value"
        chart.x_axis.title = "Metric"
        chart.add_data(Reference(ws, min_col=2, min_row=8, max_row=last_row), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=9, max_row=last_row))
        chart.height = 7
        chart.width = 13
        ws.add_chart(chart, "G4")

    _auto_size_workbook(wb)
    return _save_xlsx_workbook(session, wb, filename)


def save_docx_edit(
    document_id: str,
    *,
    text: str,
    filename: str = "cloak_preview_edited_document.docx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="docx")
    if not text.strip():
        raise PreviewEditError("No document text supplied")
    _assert_canvas_safe(text, session)
    blocks = _text_to_blocks(text)
    try:
        blob = doc_authoring.blocks_to_docx_bytes(blocks)
    except doc_authoring.AuthoringError as exc:
        raise PreviewEditError(str(exc)) from exc
    session.rendered_variants["synthesized"] = blob
    return canvas_store.write(session.document_id, _safe_name(filename, ".docx"), blob)


def append_docx_section(
    document_id: str,
    *,
    heading: str,
    paragraphs: list[str] | None = None,
    bullets: list[str] | None = None,
    filename: str = "cloak_agent_edited_document.docx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="docx")
    if not heading.strip():
        raise PreviewEditError("Section heading is required")
    doc = Document(io.BytesIO(_synthesized_bytes(session)))
    doc.add_heading(heading.strip(), level=2)
    for para in paragraphs or []:
        if para.strip():
            doc.add_paragraph(para.strip())
    for bullet in bullets or []:
        if bullet.strip():
            doc.add_paragraph(bullet.strip(), style="List Bullet")
    visible = "\n".join(p.text for p in doc.paragraphs)
    _assert_canvas_safe(visible, session)
    out = io.BytesIO()
    doc.save(out)
    blob = out.getvalue()
    session.rendered_variants["synthesized"] = blob
    return canvas_store.write(session.document_id, _safe_name(filename, ".docx"), blob)


def append_docx_review_pack(
    document_id: str,
    *,
    title: str = "Agent Review Pack",
    filename: str = "cloak_agent_review_document.docx",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="docx")
    clean_title = title.strip() or "Agent Review Pack"
    doc = Document(io.BytesIO(_synthesized_bytes(session)))
    section = doc.sections[0]
    section.header.paragraphs[0].text = "Cloak synthesized workspace"
    section.footer.paragraphs[0].text = "Original values remain inside the local boundary"

    doc.add_page_break()
    doc.add_heading(clean_title, level=1)
    doc.add_paragraph(
        "This protected review pack was appended to the Synthesized preview. "
        "It gives the agent a Word-style place for comments, tracked-decision notes, "
        "tables, and action owners without using original document values."
    )
    doc.add_heading("Review Comments", level=2)
    for item in [
        "Comment: verify synthesized assumptions before export.",
        "Tracked decision: retain formulas and non-identifying financial values.",
        "Open item: confirm outbound report wording before reveal.",
    ]:
        doc.add_paragraph(item, style="List Bullet")
    doc.add_heading("Action Table", level=2)
    table = doc.add_table(rows=4, cols=3)
    table.style = "Light Grid Accent 1"
    rows = [
        ("Area", "Owner", "Status"),
        ("Entity boundary", "Agent", "Protected"),
        ("Financial model", "Agent", "Draft"),
        ("Export pack", "User", "Review"),
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, value in enumerate(row):
            table.rows[r_idx].cells[c_idx].text = value

    visible = "\n".join(
        [p.text for p in doc.paragraphs]
        + [cell.text for table in doc.tables for row in table.rows for cell in row.cells]
    )
    _assert_canvas_safe(visible, session)
    out = io.BytesIO()
    doc.save(out)
    blob = out.getvalue()
    session.rendered_variants["synthesized"] = blob
    return canvas_store.write(session.document_id, _safe_name(filename, ".docx"), blob)


def save_pdf_edit(
    document_id: str,
    *,
    note: str,
    kind: str = "comment",
    tone: str = "acrobat",
    filename: str = "cloak_preview_edited_pdf.pdf",
) -> canvas_store.Artifact:
    session = _session(document_id, expected_format="pdf")
    clean_note = note.strip() or "Protected preview copy saved from Cloak."
    _assert_canvas_safe(clean_note, session)

    doc = pymupdf.open(stream=_synthesized_bytes(session), filetype="pdf")
    page = doc[0]
    label, stroke, fill = _pdf_note_style(kind, tone)
    rect = pymupdf.Rect(42, 42, 570, 132)
    page.draw_rect(rect, color=stroke, fill=fill, width=0.8)
    wrapped_note = "\n".join(textwrap.wrap(clean_note, width=76, break_long_words=False))
    page.insert_textbox(
        pymupdf.Rect(rect.x0 + 12, rect.y0 + 12, rect.x1 - 12, rect.y1 - 12),
        f"Cloak {label.upper()}\n{wrapped_note}",
        fontsize=9.5,
        fontname="helv",
        color=(0.07, 0.10, 0.16),
    )
    blob = doc.tobytes(garbage=3, deflate=True)
    session.rendered_variants["synthesized"] = blob
    return canvas_store.write(session.document_id, _safe_name(filename, ".pdf"), blob)


def _synthesized_bytes(session: Session) -> bytes:
    if "synthesized" in session.rendered_variants:
        return session.rendered_variants["synthesized"]
    replace_session(session)
    phi_map_session(session)
    mapping = variant_renderer.build_mapping(session, variant="synthesized")
    blob = format_adapter.render_variant(session, mapping, variant="synthesized")
    session.rendered_variants["synthesized"] = blob
    return blob


def _load_synthesized_workbook(session: Session):
    return load_workbook(io.BytesIO(_synthesized_bytes(session)), data_only=False)


def _sheet(wb: Any, sheet_name: str):
    if sheet_name in wb.sheetnames:
        return wb[sheet_name]
    raise PreviewEditError(f"Sheet not found: {sheet_name}")


def _fresh_sheet_name(wb: Any, base: str) -> str:
    if base not in wb.sheetnames:
        return base
    for idx in range(2, 100):
        candidate = f"{base} {idx}"
        if candidate not in wb.sheetnames:
            return candidate
    raise PreviewEditError(f"Could not create a unique sheet named {base}")


def _numeric_columns(ws: Any) -> list[int]:
    columns: list[int] = []
    for col_idx in range(1, ws.max_column + 1):
        count = 0
        for row_idx in range(2, min(ws.max_row, 80) + 1):
            value = ws.cell(row=row_idx, column=col_idx).value
            if isinstance(value, (int, float)) or (
                isinstance(value, str) and value.startswith("=")
            ):
                count += 1
        if count >= 2:
            columns.append(col_idx)
    return columns


def _auto_size_workbook(wb: Any) -> None:
    for ws in wb.worksheets:
        for col_idx in range(1, ws.max_column + 1):
            letter = get_column_letter(col_idx)
            width = 10
            for cell in ws[letter]:
                if cell.value is None:
                    continue
                width = max(width, min(34, len(str(cell.value)) + 2))
            ws.column_dimensions[letter].width = width


def _save_xlsx_workbook(session: Session, wb: Any, filename: str) -> canvas_store.Artifact:
    _assert_canvas_safe(_workbook_visible_text(wb), session)
    out = io.BytesIO()
    wb.save(out)
    blob = out.getvalue()
    session.rendered_variants["synthesized"] = blob
    return canvas_store.write(session.document_id, _safe_name(filename, ".xlsx"), blob)


def _workbook_visible_text(wb: Any) -> str:
    parts: list[str] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None:
                    parts.append(str(cell.value))
    return "\n".join(parts)


def _pdf_note_style(
    kind: str,
    tone: str = "acrobat",
) -> tuple[str, tuple[float, float, float], tuple[float, float, float]]:
    labels = {
        "comment": "comment",
        "stamp": "stamp",
        "redaction": "redaction note",
        "organize": "organize note",
        "fill_sign": "fill and sign note",
        "watermark": "watermark",
        "callout": "callout",
        "signature": "signature",
        "bookmark": "bookmark",
    }
    tones = {
        "acrobat": ((0.77, 0.08, 0.18), (1.0, 0.90, 0.90)),
        "cloak": ((0.03, 0.49, 0.54), (0.90, 0.99, 1.0)),
        "review": ((0.60, 0.36, 0.00), (1.0, 0.96, 0.78)),
        "approved": ((0.06, 0.49, 0.25), (0.90, 0.98, 0.93)),
        "violet": ((0.36, 0.25, 0.70), (0.94, 0.91, 1.0)),
    }
    stroke, fill = tones.get(tone, tones["acrobat"])
    return labels.get(kind, labels["comment"]), stroke, fill


def _session(document_id: str, *, expected_format: str) -> Session:
    session = store.get(document_id)
    if not session:
        raise PreviewEditError(f"No session for {document_id}")
    if session.source_format != expected_format:
        raise PreviewEditError(
            f"Preview edit expected {expected_format.upper()}, got {session.source_format.upper()}"
        )
    return session


def _text_to_blocks(text: str) -> list[dict[str, Any]]:  # noqa: PLR0915
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    blocks: list[dict[str, Any]] = [
        {"type": "heading", "level": 1, "content": "Cloak Preview Edit"}
    ]
    buffer: list[str] = []
    bullet_buffer: list[str] = []
    table_buffer: list[list[str]] = []

    def flush_paragraph() -> None:
        nonlocal buffer
        if buffer:
            blocks.append({"type": "paragraph", "content": " ".join(buffer)})
            buffer = []

    def flush_bullets() -> None:
        nonlocal bullet_buffer
        if bullet_buffer:
            blocks.append({"type": "list", "items": bullet_buffer, "ordered": False})
            bullet_buffer = []

    def flush_table() -> None:
        nonlocal table_buffer
        if table_buffer:
            blocks.append({"type": "table", "rows": table_buffer})
            table_buffer = []

    for line in lines:
        if line == "[[PAGE_BREAK]]":
            flush_paragraph()
            flush_bullets()
            flush_table()
            blocks.append({"type": "page_break"})
            continue
        if line.startswith("#"):
            flush_paragraph()
            flush_bullets()
            flush_table()
            marker, _, content = line.partition(" ")
            level = min(3, max(1, len(marker)))
            blocks.append({"type": "heading", "level": level, "content": content.strip()})
            continue
        if line.startswith("- "):
            flush_paragraph()
            flush_table()
            bullet_buffer.append(line[2:].strip())
            continue
        if line.startswith("|") and line.endswith("|"):
            flush_paragraph()
            flush_bullets()
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            # Markdown separator row, e.g. |---|---|.
            if cells and all(set(cell) <= {"-", ":"} for cell in cells):
                continue
            table_buffer.append(cells)
            continue
        if line:
            flush_bullets()
            flush_table()
            buffer.append(line)
            continue
        flush_paragraph()
        flush_bullets()
        flush_table()
    flush_paragraph()
    flush_bullets()
    flush_table()
    if len(blocks) == 1:
        blocks.append({"type": "paragraph", "content": text.strip()})
    return blocks


def _safe_name(filename: str, suffix: str) -> str:
    name = filename or f"cloak_preview_edit{suffix}"
    if not name.endswith(suffix):
        name = f"{name.rstrip('.')}{suffix}"
    return name


def _assert_canvas_safe(text: str, session: Session) -> None:
    forbidden = [
        r.original for r in session.replacements
        if r.original and r.policy == "swap"
    ]
    _enforce_trust_boundary(text, forbidden_values=forbidden, session_id=session.document_id)
