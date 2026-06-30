"""Local document action builders for the protected workspace.

These are deterministic, local-first actions the chat agent can call when the
user wants it to *work with* a document instead of only discussing it. The
builders never call an external model. They operate on the session's synthetic
view and write real artifacts back into the per-session protected workspace.
"""

from __future__ import annotations

import io
from collections import Counter
from typing import Literal

import pymupdf
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Pt
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.services import canvas_store, format_adapter, variant_renderer
from app.services.llm_client import _enforce_trust_boundary
from app.services.phi_mapper import phi_map_session
from app.services.replacer import mask_originals, replace_session
from app.session import Session, store

StudioAction = Literal["excel-model", "word-pack", "pdf-export", "data-email"]


class StudioError(RuntimeError):
    """Raised when a document action cannot be completed."""


def run_action(document_id: str, action: StudioAction) -> canvas_store.Artifact:
    session = store.get(document_id)
    if not session:
        raise StudioError(f"No session for {document_id}")

    replace_session(session)
    phi_map_session(session)

    if action == "excel-model":
        return build_excel_model(session)
    if action == "word-pack":
        return build_word_pack(session)
    if action == "pdf-export":
        return build_pdf_export(session)
    if action == "data-email":
        return build_data_email(session)
    raise StudioError(f"Unknown studio action: {action}")


def build_excel_model(session: Session) -> canvas_store.Artifact:
    source_wb = _load_synthetic_source_workbook(session)
    source_rows, numeric_values, formula_refs = _snapshot_workbook(source_wb)
    entity_counts = Counter(r.entity_type for r in session.replacements if r.policy == "swap")
    policy_counts = Counter(r.policy for r in session.replacements)

    wb = Workbook()
    ws_dash = wb.active
    ws_dash.title = "Dashboard"
    ws_lab = wb.create_sheet("Formula Lab")
    ws_policy = wb.create_sheet("Entity Policy")
    ws_snapshot = wb.create_sheet("Source Snapshot")

    _write_dashboard(ws_dash, session, policy_counts, entity_counts, numeric_values, formula_refs)
    _write_formula_lab(ws_lab)
    _write_policy(ws_policy, entity_counts, policy_counts)
    _write_snapshot(ws_snapshot, source_rows)

    for ws in wb.worksheets:
        _style_sheet(ws)

    _add_dashboard_charts(ws_dash, entity_counts, numeric_values)

    try:
        wb.calculation.fullCalcOnLoad = True
    except AttributeError:
        pass

    out = io.BytesIO()
    wb.save(out)
    blob = out.getvalue()
    _assert_canvas_safe(_workbook_visible_text(wb), session)
    return _write_workspace_artifact(
        session,
        "cloak_excel_formula_studio.xlsx",
        blob,
    )


def build_word_pack(session: Session) -> canvas_store.Artifact:
    synthetic = _synthetic_text(session)
    entity_counts = Counter(r.entity_type for r in session.replacements if r.policy == "swap")
    policy_counts = Counter(r.policy for r in session.replacements)

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)

    doc.add_heading("Cloak Document Work Pack", level=1)
    doc.add_paragraph(
        "Generated locally from the protected synthetic view. Raw entity values remain "
        "inside the local boundary."
    )

    doc.add_heading("Document Actions", level=2)
    action_table = doc.add_table(rows=1, cols=3)
    action_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    action_table.style = "Light Grid Accent 1"
    action_table.rows[0].cells[0].text = "Action"
    action_table.rows[0].cells[1].text = "Output"
    action_table.rows[0].cells[2].text = "Boundary"
    for row in [
        ("Excel model", "Formula workbook with charts", "Synthetic entities, retained numbers"),
        ("Word pack", "Executive brief and task list", "Synthetic text only"),
        ("PDF export", "Board-ready summary PDF", "No raw swapped values"),
    ]:
        cells = action_table.add_row().cells
        for idx, value in enumerate(row):
            cells[idx].text = value

    doc.add_heading("Entity Policy Summary", level=2)
    policy_table = doc.add_table(rows=1, cols=3)
    policy_table.style = "Light Grid Accent 1"
    policy_table.rows[0].cells[0].text = "Policy"
    policy_table.rows[0].cells[1].text = "Count"
    policy_table.rows[0].cells[2].text = "Meaning"
    meanings = {
        "swap": "Entity-linking values become synthetic stand-ins.",
        "retain": "Numbers and calculation-critical values remain usable.",
        "block": "Highly sensitive values should not leave the boundary.",
    }
    for key in ["swap", "retain", "block"]:
        cells = policy_table.add_row().cells
        cells[0].text = key.upper()
        cells[1].text = str(policy_counts.get(key, 0))
        cells[2].text = meanings[key]

    doc.add_heading("Top Entity Types", level=2)
    for entity, count in entity_counts.most_common(8):
        doc.add_paragraph(f"{_entity_label(entity)}: {count}", style="List Bullet")

    doc.add_heading("Synthetic Document Notes", level=2)
    for para in _safe_paragraphs(synthetic, limit=7):
        doc.add_paragraph(para)

    doc.add_heading("Next Agent Tasks", level=2)
    for task in [
        "Build scenario formulas in the Excel model.",
        "Create follow-up tables and narrative sections in this Word pack.",
        "Generate a PDF export for sharing or review.",
        "Keep restoration local until the user chooses to reveal originals.",
    ]:
        doc.add_paragraph(task, style="List Bullet")

    out = io.BytesIO()
    doc.save(out)
    visible = "\n".join(p.text for p in doc.paragraphs)
    _assert_canvas_safe(visible, session)
    return _write_workspace_artifact(
        session,
        "cloak_word_work_pack.docx",
        out.getvalue(),
    )


def build_pdf_export(session: Session) -> canvas_store.Artifact:
    entity_counts = Counter(r.entity_type for r in session.replacements if r.policy == "swap")
    policy_counts = Counter(r.policy for r in session.replacements)
    synthetic_notes = _safe_paragraphs(_synthetic_text(session), limit=5)

    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    _pdf_title(page, "Cloak Protected PDF Export", 54)
    _pdf_text(page, "Local protected workspace output. Synthetic entities only.", 54, 94, size=10)

    y = 138
    cards = [
        ("Source", session.source_format.upper()),
        ("Swapped", str(policy_counts.get("swap", 0))),
        ("Retained", str(policy_counts.get("retain", 0))),
        ("Raw leaves", "0"),
    ]
    for idx, (label, value) in enumerate(cards):
        x = 54 + idx * 126
        page.draw_rect(pymupdf.Rect(x, y, x + 108, y + 68), color=(0.15, 0.38, 0.82), width=0.8)
        _pdf_text(page, label.upper(), x + 10, y + 18, size=7, color=(0.1, 0.42, 0.9))
        _pdf_text(page, value, x + 10, y + 48, size=18)

    y = 246
    _pdf_section(page, "Document Workbench", y)
    y += 30
    for line in [
        "Excel: formula model, charts, policy ledger, and synthetic source snapshot.",
        "Word: structured work pack with entity policy summary and next tasks.",
        "PDF: board-ready export generated locally from the protected view.",
    ]:
        _pdf_bullet(page, line, 72, y)
        y += 24

    y += 12
    _pdf_section(page, "Top Entity Types", y)
    y += 30
    for entity, count in entity_counts.most_common(7):
        _pdf_bullet(page, f"{_entity_label(entity)}: {count}", 72, y)
        y += 22

    if synthetic_notes:
        page = doc.new_page(width=612, height=792)
        _pdf_title(page, "Synthetic Notes", 54)
        y = 104
        for para in synthetic_notes:
            y = _pdf_box(page, para, 54, y, width=504)
            y += 14

    blob = doc.tobytes(garbage=3, deflate=True)
    _assert_canvas_safe("\n".join(synthetic_notes), session)
    return _write_workspace_artifact(
        session,
        "cloak_protected_pdf_export.pdf",
        blob,
    )


def build_data_email(session: Session) -> canvas_store.Artifact:
    source_wb = _load_synthetic_source_workbook(session)
    source_rows, numeric_values, formula_refs = _snapshot_workbook(source_wb)
    synthetic = _synthetic_text(session)
    entity_counts = Counter(r.entity_type for r in session.replacements if r.policy == "swap")
    policy_counts = Counter(r.policy for r in session.replacements)

    lines: list[str] = [
        "# Cloak Synthetic Data Report + Email Draft",
        "",
        "Generated locally from the protected synthetic view. Raw swapped values were not used.",
        "",
        "## Subject",
        "",
        "Protected financial workbook review: synthetic data points, formulas, and workspace outputs",
        "",
        "## Executive Report",
        "",
        "| Data point | Value | Boundary |",
        "|---|---:|---|",
        f"| Source format | {session.source_format.upper()} | Local session |",
        f"| Swapped entities | {policy_counts.get('swap', 0)} | Synthetic twins only |",
        f"| Retained values | {policy_counts.get('retain', 0)} | Calculation-safe data |",
        f"| Entity types | {len(entity_counts)} | Aggregated counts |",
        f"| Numeric cells captured | {len(numeric_values)} | Synthesized workbook snapshot |",
        f"| Formula cells captured | {len(formula_refs)} | Synthesized workbook snapshot |",
        "",
        "## Email Body",
        "",
        "Hi team,",
        "",
        "I reviewed the protected workbook inside Cloak. The attached workspace outputs can be "
        "shared for analysis because they were generated from the synthesized document view "
        "inside the local boundary. The model can reason over the figures, formulas, and "
        "charts, but raw swapped identity values stay local until the user chooses to reveal "
        "them.",
        "",
        "Key points:",
    ]
    for label, value, boundary in _key_data_points(
        policy_counts,
        entity_counts,
        numeric_values,
        formula_refs,
    ):
        lines.append(f"- {label}: {value} ({boundary})")

    lines.extend([
        "",
        "Recommended workspace outputs:",
        "- Excel model: formula workbook with charts and a synthetic source snapshot.",
        "- Word pack: structured work brief for follow-up edits.",
        "- PDF export: board-ready summary generated from the protected view.",
        "",
        "Regards,",
        "",
        "Cloak local workspace",
        "",
        "## Data Points",
        "",
        "| Type | Source | Value | Boundary |",
        "|---|---|---:|---|",
    ])
    for sheet, coord, value in numeric_values:
        lines.append(
            f"| Numeric cell | {_md_cell(sheet)}!{_md_cell(coord)} | "
            f"{_format_number(value)} | Retained for formulas |"
        )
    for sheet, coord in formula_refs:
        lines.append(
            f"| Formula cell | {_md_cell(sheet)}!{_md_cell(coord)} | formula | "
            "Recalculates locally |"
        )
    for entity, count in entity_counts.most_common():
        lines.append(
            f"| Entity type | {_md_cell(_entity_label(entity))} | {count} | Synthetic twin count |"
        )

    lines.extend([
        "",
        "## Source Snapshot",
        "",
        "| Row | Values |",
        "|---:|---|",
    ])
    for row_idx, row in enumerate(source_rows, start=1):
        clean = " | ".join(_md_cell(cell) for cell in row if cell != "")
        lines.append(f"| {row_idx} | {clean or '-'} |")

    notes = _safe_paragraphs(synthetic, limit=6)
    if notes:
        lines.extend(["", "## Synthetic Notes", ""])
        for para in notes:
            lines.append(f"- {_md_cell(para)}")

    content = "\n".join(lines).strip() + "\n"
    _assert_canvas_safe(content, session)
    return _write_workspace_artifact(
        session,
        "cloak_synthetic_report_email.md",
        content.encode("utf-8"),
    )


def _write_workspace_artifact(
    session: Session,
    filename: str,
    blob: bytes,
) -> canvas_store.Artifact:
    return canvas_store.write(session.document_id, filename, blob)


def _key_data_points(
    policy_counts: Counter[str],
    entity_counts: Counter[str],
    numeric_values: list[tuple[str, str, float]],
    formula_refs: list[tuple[str, str]],
) -> list[tuple[str, str, str]]:
    points: list[tuple[str, str, str]] = [
        ("Swapped entities", str(policy_counts.get("swap", 0)), "synthetic only"),
        ("Retained values", str(policy_counts.get("retain", 0)), "calculation safe"),
        ("Entity classes", str(len(entity_counts)), "aggregated"),
        ("Numeric points", str(len(numeric_values)), "from synthesized workbook"),
        ("Formula points", str(len(formula_refs)), "from synthesized workbook"),
    ]
    if numeric_values:
        total_formula = "=SUM(Data Points numeric values)"
        points.append(("Report total", total_formula, "calculated in the Excel model"))
    for entity, count in entity_counts.most_common(5):
        points.append((f"{_entity_label(entity)} count", str(count), "synthetic aggregate"))
    return points


def _format_number(value: float) -> str:
    if value.is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}"


def _md_cell(value: object) -> str:
    text = str(value).replace("\n", " ").replace("\r", " ").strip()
    return text.replace("|", "\\|")


def _entity_label(entity: str) -> str:
    return entity.replace("_", " ").upper()


def _load_synthetic_source_workbook(session: Session) -> Workbook | None:
    if session.source_format != "xlsx":
        return None
    mapping = variant_renderer.build_mapping(session, variant="synthesized")
    rendered = format_adapter.render_variant(session, mapping, variant="synthesized")
    return load_workbook(io.BytesIO(rendered), data_only=False)


def _snapshot_workbook(
    wb: Workbook | None,
) -> tuple[list[list[str]], list[tuple[str, str, float]], list[tuple[str, str]]]:
    if wb is None:
        return (
            [["Source format", "No spreadsheet source"], ["Workspace mode", "Generated model"]],
            [],
            [],
        )
    numeric_values: list[tuple[str, str, float]] = []
    formula_refs: list[tuple[str, str]] = []
    snapshot: list[list[str]] = []
    ws = wb.worksheets[0]
    max_row = min(ws.max_row, 250)
    max_col = min(ws.max_column, 18)
    for row in ws.iter_rows(min_row=1, max_row=max_row, min_col=1, max_col=max_col):
        values: list[str] = []
        for cell in row:
            value = cell.value
            if isinstance(value, str) and value.startswith("="):
                formula_refs.append((ws.title, cell.coordinate))
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                numeric_values.append((ws.title, cell.coordinate, float(value)))
            values.append("" if value is None else str(value))
        snapshot.append(values)
    return snapshot, numeric_values[:200], formula_refs[:200]


def _write_dashboard(
    ws: object,
    session: Session,
    policy_counts: Counter[str],
    entity_counts: Counter[str],
    numeric_values: list[tuple[str, str, float]],
    formula_refs: list[tuple[str, str]],
) -> None:
    rows = [
        ["Metric", "Value"],
        ["Source format", session.source_format.upper()],
        ["Swapped entities", policy_counts.get("swap", 0)],
        ["Retained values", policy_counts.get("retain", 0)],
        ["Entity types", len(entity_counts)],
        ["Numeric cells sampled", len(numeric_values)],
        ["Formula cells sampled", len(formula_refs)],
        ["First-year model", "='Formula Lab'!B4"],
        ["Four-year model", "='Formula Lab'!B5"],
    ]
    for row in rows:
        ws.append(row)

    ws["D1"] = "Entity Type"
    ws["E1"] = "Count"
    for idx, (entity, count) in enumerate(entity_counts.most_common(10), start=2):
        ws[f"D{idx}"] = _entity_label(entity)
        ws[f"E{idx}"] = count

    ws["G1"] = "Numeric Sample"
    ws["H1"] = "Value"
    for idx, (_, coord, value) in enumerate(numeric_values[:12], start=2):
        ws[f"G{idx}"] = coord
        ws[f"H{idx}"] = value


def _write_formula_lab(ws: object) -> None:
    rows = [
        ["Model Line", "Formula / Value", "Excel Logic"],
        ["Swap total", "=Dashboard!B3", "Linked from policy counts"],
        ["Retain total", "=Dashboard!B4", "Numbers remain usable"],
        ["First-year cash exposure", "=SUM(Dashboard!H2:H13)", "Sums retained numeric cells"],
        ["Four-year headline exposure", "=B4*4", "Uses formula, not hardcoded output"],
        ["Average numeric sample", "=AVERAGE(Dashboard!H2:H13)", "Model recalculates in Excel"],
        ["Entity-type coverage", "=COUNTA(Dashboard!D2:D11)", "Counts synthetic entity classes"],
    ]
    for row in rows:
        ws.append(row)
    ws["B4"].number_format = "$#,##0"
    ws["B5"].number_format = "$#,##0"
    ws["B6"].number_format = "$#,##0"


def _write_policy(ws: object, entity_counts: Counter[str], policy_counts: Counter[str]) -> None:
    ws.append(["Policy", "Count", "Interpretation"])
    for policy, meaning in [
        ("swap", "Entity-linking values replaced with synthetic twins"),
        ("retain", "Calculation-critical values kept usable"),
        ("block", "High-risk values should not leave the boundary"),
    ]:
        ws.append([policy, policy_counts.get(policy, 0), meaning])
    ws.append([])
    ws.append(["Entity Type", "Count"])
    for entity, count in entity_counts.most_common():
        ws.append([_entity_label(entity), count])


def _write_snapshot(ws: object, source_rows: list[list[str]]) -> None:
    for row in source_rows:
        ws.append(row)


def _add_dashboard_charts(
    ws: object,
    entity_counts: Counter[str],
    numeric_values: list[tuple[str, str, float]],
) -> None:
    if entity_counts:
        bar = BarChart()
        bar.title = "Synthetic Entity Mix"
        bar.y_axis.title = "Count"
        bar.x_axis.title = "Entity type"
        data_end = min(11, 1 + len(entity_counts))
        data = Reference(ws, min_col=5, min_row=1, max_row=data_end)
        cats = Reference(ws, min_col=4, min_row=2, max_row=data_end)
        bar.add_data(data, titles_from_data=True)
        bar.set_categories(cats)
        bar.height = 8
        bar.width = 13
        ws.add_chart(bar, "J2")

        pie = PieChart()
        pie.title = "Entity Policy Distribution"
        policy_data = Reference(ws, min_col=2, min_row=3, max_row=4)
        policy_cats = Reference(ws, min_col=1, min_row=3, max_row=4)
        pie.add_data(policy_data, titles_from_data=False)
        pie.set_categories(policy_cats)
        pie.height = 7
        pie.width = 9
        ws.add_chart(pie, "J18")

    if numeric_values:
        line = LineChart()
        line.title = "Retained Numeric Sample"
        line.y_axis.title = "Value"
        line.add_data(Reference(ws, min_col=8, min_row=1, max_row=min(13, len(numeric_values) + 1)),
                      titles_from_data=True)
        line.set_categories(Reference(ws, min_col=7, min_row=2, max_row=min(13, len(numeric_values) + 1)))
        line.height = 7
        line.width = 13
        ws.add_chart(line, "J34")


def _style_sheet(ws: object) -> None:
    header = PatternFill("solid", fgColor="DDEEFF")
    side = Side(style="thin", color="B9CBE4")
    for row in ws.iter_rows():
        for cell in row:
            cell.border = Border(top=side, right=side, bottom=side, left=side)
            cell.alignment = Alignment(vertical="top")
            if cell.row == 1 and cell.value not in (None, ""):
                cell.fill = header
                cell.font = Font(bold=True, color="1F2937")
    for col_idx in range(1, min(ws.max_column, 20) + 1):
        letter = get_column_letter(col_idx)
        width = 12
        for cell in ws[letter]:
            if cell.value is not None:
                width = max(width, min(34, len(str(cell.value)) + 2))
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "A2"


def _workbook_visible_text(wb: Workbook) -> str:
    parts: list[str] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None:
                    parts.append(str(cell.value))
    return "\n".join(parts)


def _synthetic_text(session: Session) -> str:
    text = session.synthesized_text or session.transformed_text
    if not text.strip():
        raise StudioError("Synthetic document view is not ready")
    text = mask_originals(text, session)
    _assert_canvas_safe(text, session)
    return text


def _safe_paragraphs(text: str, *, limit: int) -> list[str]:
    paras = [p.strip() for p in text.splitlines() if p.strip()]
    if not paras:
        return []
    return [p[:420] for p in paras[:limit]]


def _assert_canvas_safe(text: str, session: Session) -> None:
    forbidden = [
        r.original for r in session.replacements
        if r.original and r.policy == "swap"
    ]
    _enforce_trust_boundary(text, forbidden_values=forbidden, session_id=session.document_id)


def _pdf_title(page: object, text: str, x: float) -> None:
    _pdf_text(page, text, x, 66, size=24)
    page.draw_line((x, 78), (558, 78), color=(0.1, 0.42, 0.9), width=0.8)


def _pdf_section(page: object, text: str, y: float) -> None:
    _pdf_text(page, text.upper(), 54, y, size=10, color=(0.1, 0.42, 0.9))
    page.draw_line((54, y + 9), (558, y + 9), color=(0.72, 0.78, 0.86), width=0.5)


def _pdf_text(
    page: object,
    text: str,
    x: float,
    y: float,
    *,
    size: float = 11,
    color: tuple[float, float, float] = (0.07, 0.10, 0.16),
) -> None:
    page.insert_text((x, y), text, fontsize=size, fontname="helv", color=color)


def _pdf_bullet(page: object, text: str, x: float, y: float) -> None:
    page.draw_circle((x - 12, y - 3), 2, color=(0.0, 0.72, 0.65), fill=(0.0, 0.72, 0.65))
    page.insert_textbox(
        pymupdf.Rect(x, y - 14, 540, y + 8),
        text,
        fontsize=10,
        fontname="helv",
        color=(0.07, 0.10, 0.16),
    )


def _pdf_box(page: object, text: str, x: float, y: float, *, width: float) -> float:
    rect = pymupdf.Rect(x, y, x + width, y + 96)
    inner = pymupdf.Rect(rect.x0 + 12, rect.y0 + 12, rect.x1 - 12, rect.y1 - 12)
    page.draw_rect(rect, color=(0.72, 0.78, 0.86), width=0.6)
    page.insert_textbox(
        inner,
        text,
        fontsize=10,
        fontname="helv",
        color=(0.07, 0.10, 0.16),
    )
    return rect.y1
