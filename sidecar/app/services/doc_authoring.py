"""Render structured tool-call input into office-document bytes.

Inverse of Phase 1's ``docx_extract`` / ``xlsx_extract``. Used by the
agent canvas-write tools (Phase 2): the LLM emits a structured payload
describing a brief, table, or sheet; we turn it into real ``.docx`` /
``.xlsx`` / ``.md`` bytes that land in the per-session canvas.

Trust boundary: caller is responsible for running the rendered bytes
through ``llm_client._enforce_trust_boundary`` BEFORE writing them out.
"""

from __future__ import annotations

import io
import re
from typing import Any, Literal

from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.cell import get_column_letter, range_boundaries

BlockType = Literal["heading", "paragraph", "list", "table", "page_break"]

_PLACEHOLDER_RE = re.compile(r"^\{\{[A-Z_]+_\d+\}\}$")
_NUMBER_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")
_CURRENCY_RE = re.compile(r"^(?:A?\$)\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)$")
_PERCENT_RE = re.compile(r"^([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)%$")


class AuthoringError(ValueError):
    """Raised when the structured payload from the model is malformed."""


def markdown_to_bytes(content: str) -> bytes:
    if not isinstance(content, str):
        raise AuthoringError("markdown content must be a string")
    return content.encode("utf-8")


def blocks_to_docx_bytes(blocks: list[dict[str, Any]]) -> bytes:  # noqa: PLR0912
    """Render a list of block dicts into a .docx file.

    Block shapes:
      {"type": "heading", "level": 1-3, "content": str}
      {"type": "paragraph", "content": str}
      {"type": "list", "items": [str, ...], "ordered": bool=False}
      {"type": "table", "rows": [[str, ...], ...]}  # first row = header
      {"type": "page_break"}
    """
    if not isinstance(blocks, list) or not blocks:
        raise AuthoringError("blocks must be a non-empty list")

    doc = Document()
    style = doc.styles["Normal"]
    style.font.size = Pt(11)

    for i, block in enumerate(blocks):
        if not isinstance(block, dict) or "type" not in block:
            raise AuthoringError(f"block #{i} missing 'type'")
        btype = block["type"]
        if btype == "heading":
            level = int(block.get("level", 1))
            level = max(1, min(level, 3))
            doc.add_heading(str(block.get("content", "")), level=level)
        elif btype == "paragraph":
            doc.add_paragraph(str(block.get("content", "")))
        elif btype == "list":
            items = block.get("items") or []
            ordered = bool(block.get("ordered"))
            style_name = "List Number" if ordered else "List Bullet"
            for item in items:
                doc.add_paragraph(str(item), style=style_name)
        elif btype == "table":
            rows = block.get("rows") or []
            if not rows:
                continue
            cols = max(len(r) for r in rows)
            table = doc.add_table(rows=len(rows), cols=cols)
            table.style = "Light Grid Accent 1"
            for r_idx, row in enumerate(rows):
                for c_idx in range(cols):
                    cell_text = row[c_idx] if c_idx < len(row) else ""
                    table.rows[r_idx].cells[c_idx].text = str(cell_text)
        elif btype == "page_break":
            paragraph = doc.add_paragraph()
            paragraph.add_run().add_break(WD_BREAK.PAGE)
        else:
            raise AuthoringError(f"unknown block type: {btype}")

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def sheets_to_xlsx_bytes(sheets: list[dict[str, Any]]) -> bytes:
    """Render a list of sheet dicts into a .xlsx workbook.

    Sheet shape:
      {
        "name": str,
        "rows": [[cell, ...], ...],
        "charts": [
          {
            "type": "bar" | "line" | "pie",
            "title": str,
            "dataRange": "B1:B5",
            "categoriesRange": "A2:A5",
            "anchor": "E2",
            "titlesFromData": true,
          }
        ]
      }

    Cells may be numbers, booleans, strings, formulas beginning with "=",
    or numeric-looking strings (currency, percent, comma-separated values).
    String PII placeholders remain text.
    """
    if not isinstance(sheets, list) or not sheets:
        raise AuthoringError("sheets must be a non-empty list")

    wb = Workbook()
    wb.remove(wb.active)

    for i, sheet in enumerate(sheets):
        if not isinstance(sheet, dict):
            raise AuthoringError(f"sheet #{i} must be an object")
        name = str(sheet.get("name") or f"Sheet{i + 1}")[:31]
        rows = sheet.get("rows") or []
        if not isinstance(rows, list):
            raise AuthoringError(f"sheet '{name}' rows must be a list")
        ws = wb.create_sheet(title=name)
        for r_idx, row in enumerate(rows, start=1):
            if not isinstance(row, list):
                raise AuthoringError(f"sheet '{name}' row must be a list")
            for c_idx, raw_cell in enumerate(row, start=1):
                cell_value, number_format = _coerce_cell(raw_cell)
                cell = ws.cell(row=r_idx, column=c_idx, value=cell_value)
                if number_format:
                    cell.number_format = number_format
                if r_idx == 1 and cell_value not in (None, ""):
                    cell.font = Font(bold=True)
                _apply_cell_style(cell, raw_cell)
        _auto_size_columns(ws)
        _apply_sheet_charts(ws, sheet)

    if not wb.worksheets:
        wb.create_sheet(title="Sheet1")

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _coerce_cell(value: Any) -> tuple[Any, str | None]:
    number_format: str | None = None
    if isinstance(value, dict):
        fmt = value.get("format")
        number_format = str(fmt) if isinstance(fmt, str) and fmt else number_format
        if "formula" in value:
            formula = str(value["formula"])
            return (formula if formula.startswith("=") else f"={formula}", number_format)
        value = value.get("value")

    if value is None or isinstance(value, (int, float, bool)):
        return value, None
    if not isinstance(value, str):
        return str(value), None

    text = value.strip()
    if not text:
        coerced: Any = ""
    elif text.startswith("'"):
        coerced = text[1:]
        number_format = number_format or "@"
    elif text.startswith("=") or _PLACEHOLDER_RE.fullmatch(text):
        coerced = text
    elif currency := _CURRENCY_RE.fullmatch(text):
        coerced = _parse_number(currency.group(1))
        number_format = number_format or "$#,##0.00"
    elif percent := _PERCENT_RE.fullmatch(text):
        coerced = _parse_number(percent.group(1)) / 100
        number_format = number_format or "0.00%"
    elif _NUMBER_RE.fullmatch(text):
        coerced = _parse_number(text)
    else:
        coerced = value

    return coerced, number_format


def _apply_cell_style(cell: Any, raw_value: Any) -> None:
    if not isinstance(raw_value, dict):
        return
    style = raw_value.get("style")
    if not isinstance(style, dict):
        style = {}

    fill = _clean_hex(style.get("fill"))
    font_color = _clean_hex(style.get("fontColor"))
    bold = bool(style.get("bold")) or bool(raw_value.get("bold"))
    align = style.get("align")
    fmt = style.get("format")

    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    if font_color or bold:
        cell.font = Font(
            bold=bold or cell.font.bold,
            color=font_color or cell.font.color,
            italic=cell.font.italic,
            size=cell.font.sz,
            name=cell.font.name,
        )
    if align in {"left", "center", "right"}:
        cell.alignment = Alignment(horizontal=str(align), vertical="top")
    if isinstance(fmt, str) and fmt:
        cell.number_format = fmt


def _clean_hex(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip("#").upper()
    if len(text) == 6 and re.fullmatch(r"[0-9A-F]{6}", text):
        return text
    return None


def _parse_number(text: str) -> int | float:
    normalized = text.replace(",", "")
    number = float(normalized) if "." in normalized else int(normalized)
    return int(number) if isinstance(number, float) and number.is_integer() else number


def _auto_size_columns(ws: Any) -> None:
    for col_idx in range(1, ws.max_column + 1):
        letter = get_column_letter(col_idx)
        width = 10
        for cell in ws[letter]:
            if cell.value is None:
                continue
            width = max(width, min(32, len(str(cell.value)) + 2))
        ws.column_dimensions[letter].width = width


def _apply_sheet_charts(ws: Any, sheet: dict[str, Any]) -> None:
    charts = sheet.get("charts") or []
    if not isinstance(charts, list):
        raise AuthoringError(f"sheet '{ws.title}' charts must be a list")
    for idx, spec in enumerate(charts):
        if not isinstance(spec, dict):
            raise AuthoringError(f"sheet '{ws.title}' chart #{idx} must be an object")

        chart_type = str(spec.get("type") or "bar").lower()
        if chart_type == "bar":
            chart = BarChart()
        elif chart_type == "line":
            chart = LineChart()
        elif chart_type == "pie":
            chart = PieChart()
        else:
            raise AuthoringError(f"unsupported chart type: {chart_type}")

        data_range = str(spec.get("dataRange") or "")
        if not data_range:
            raise AuthoringError(f"chart '{spec.get('title') or idx}' missing dataRange")
        data = _reference_from_range(ws, data_range)
        chart.add_data(data, titles_from_data=bool(spec.get("titlesFromData", True)))

        categories_range = spec.get("categoriesRange")
        if categories_range:
            chart.set_categories(_reference_from_range(ws, str(categories_range)))

        title = spec.get("title")
        if title:
            chart.title = str(title)

        chart.height = float(spec.get("height") or 7)
        chart.width = float(spec.get("width") or 12)
        ws.add_chart(chart, str(spec.get("anchor") or "E2"))


def _reference_from_range(ws: Any, cell_range: str) -> Reference:
    try:
        min_col, min_row, max_col, max_row = range_boundaries(cell_range)
    except ValueError as exc:
        raise AuthoringError(f"invalid chart range {cell_range!r}") from exc
    return Reference(
        ws,
        min_col=min_col,
        min_row=min_row,
        max_col=max_col,
        max_row=max_row,
    )


def all_text_for_boundary_check(
    *,
    markdown: str | None = None,
    blocks: list[dict[str, Any]] | None = None,
    sheets: list[dict[str, Any]] | None = None,
) -> str:
    """Concatenate every user-visible string in a payload.

    Used to scan the rendered output through ``_enforce_trust_boundary``
    BEFORE the bytes hit canvas_store. We can't grep the binary docx /
    xlsx bytes directly, so we re-derive the visible text from the
    structured input.
    """
    parts: list[str] = []
    if markdown:
        parts.append(markdown)
    for block in blocks or []:
        _append_block_text(parts, block)
    for sheet in sheets or []:
        _append_sheet_text(parts, sheet)
    return "\n".join(parts)


def _append_block_text(parts: list[str], block: object) -> None:
    if not isinstance(block, dict):
        return
    if "content" in block:
        parts.append(str(block["content"]))
    for item in block.get("items") or []:
        parts.append(str(item))
    for row in block.get("rows") or []:
        for cell in row:
            parts.append(str(cell))


def _append_sheet_text(parts: list[str], sheet: object) -> None:
    if not isinstance(sheet, dict):
        return
    for row in sheet.get("rows") or []:
        for cell in row:
            _append_cell_text(parts, cell)
    for chart in sheet.get("charts") or []:
        if isinstance(chart, dict) and chart.get("title") is not None:
            parts.append(str(chart["title"]))


def _append_cell_text(parts: list[str], cell: object) -> None:
    if isinstance(cell, dict):
        if cell.get("formula") is not None:
            parts.append(str(cell["formula"]))
        elif cell.get("value") is not None:
            parts.append(str(cell["value"]))
    elif cell is not None:
        parts.append(str(cell))
