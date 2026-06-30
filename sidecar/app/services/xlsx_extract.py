"""XLSX → list[Segment]. Uses openpyxl. Skips formulas; values only."""

from __future__ import annotations

import io

from openpyxl import load_workbook

from app.session import Segment


_BOUNDARY_LABELS = {"SWAP", "RETAIN", "BLOCK"}


class XlsxExtractionFailed(Exception):
    """Raised when the workbook cannot be opened or has no cell values."""


def extract(xlsx_bytes: bytes) -> list[Segment]:
    if not xlsx_bytes:
        raise XlsxExtractionFailed("empty XLSX bytes")
    try:
        # data_only=True so cached formula results show up as text we can
        # detect on. Real formulas (=A1+B1) are skipped by the renderer.
        wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise XlsxExtractionFailed(f"could not open XLSX: {exc}") from exc

    segments: list[Segment] = []
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                text = str(cell.value).strip()
                if not text:
                    continue
                if text.upper() in _BOUNDARY_LABELS:
                    continue
                segments.append(Segment(
                    segment_id=f"xlsx_{sheet.title}_{cell.coordinate}",
                    type="table_row",
                    text=text,
                ))
    if not segments:
        raise XlsxExtractionFailed(
            "No readable cell values found in this workbook. "
            "If the file contains only formulas without cached results, "
            "open it in Excel first, save, then re-upload."
        )
    return segments
