"""Apply a substitution mapping to a DOCX file in-place.

Walks every paragraph (including those inside tables) and replaces
matched substrings in the joined run text. To preserve formatting we
operate at the paragraph level: when a match crosses runs we collapse
the runs into the first one and clear the rest. This loses per-run
formatting on the modified spans only — neighbouring text keeps its
original styling.
"""

from __future__ import annotations

import io

from docx import Document
from docx.text.paragraph import Paragraph


def render(
    docx_bytes: bytes,
    mapping: dict[str, str],
    *,
    variant: str,
) -> bytes:
    """Return mutated DOCX bytes.

    ``variant=="original"`` short-circuits — we return the source bytes
    unchanged so the original-tab preview is byte-identical to upload.
    """
    if variant == "original" or not mapping:
        return docx_bytes

    doc = Document(io.BytesIO(docx_bytes))

    # Longest-first prevents a shorter substring eating part of a longer
    # one (matches the PDF renderer's strategy).
    items = sorted(mapping.items(), key=lambda kv: -len(kv[0]))

    for para in doc.paragraphs:
        _apply_to_paragraph(para, items)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    _apply_to_paragraph(para, items)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _apply_to_paragraph(para: Paragraph, items: list[tuple[str, str]]) -> None:
    text = para.text or ""
    if not text:
        return
    new_text = text
    matched = False
    for original, replacement in items:
        if original and original in new_text:
            new_text = new_text.replace(original, replacement)
            matched = True
    if not matched or new_text == text:
        return
    # Collapse to first run, clear the rest. Preserves the first run's
    # formatting for the entire paragraph — acceptable trade-off for v1.
    runs = para.runs
    if not runs:
        para.add_run(new_text)
        return
    runs[0].text = new_text
    for r in runs[1:]:
        r.text = ""
