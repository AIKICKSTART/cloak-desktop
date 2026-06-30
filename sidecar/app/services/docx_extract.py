"""DOCX → list[Segment]. Uses python-docx. No PII awareness here.

One segment per non-empty paragraph and per non-empty table cell. Segment
ids encode the location so the renderer can find the source element when
applying replacements.
"""

from __future__ import annotations

import io

from docx import Document

from app.session import Segment


class DocxExtractionFailed(Exception):
    """Raised when the DOCX cannot be opened or contains no readable text."""


def extract(docx_bytes: bytes) -> list[Segment]:
    if not docx_bytes:
        raise DocxExtractionFailed("empty DOCX bytes")
    try:
        doc = Document(io.BytesIO(docx_bytes))
    except Exception as exc:  # noqa: BLE001
        raise DocxExtractionFailed(f"could not open DOCX: {exc}") from exc

    segments: list[Segment] = []

    for p_idx, para in enumerate(doc.paragraphs):
        text = (para.text or "").strip()
        if not text:
            continue
        is_heading = bool(para.style and para.style.name.startswith("Heading"))
        seg_type = "heading" if is_heading else "paragraph"
        segments.append(Segment(
            segment_id=f"docx_p{p_idx}",
            type=seg_type,
            text=text,
        ))

    for t_idx, table in enumerate(doc.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                text = (cell.text or "").strip()
                if not text:
                    continue
                segments.append(Segment(
                    segment_id=f"docx_t{t_idx}_r{r_idx}_c{c_idx}",
                    type="table_row",
                    text=text,
                ))

    if not segments:
        raise DocxExtractionFailed("no readable text in DOCX")
    return segments
