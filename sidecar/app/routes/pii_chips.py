"""Chip-position endpoint.

Returns the rectangular regions where the PII chips sit on the rendered
PDF. The frontend uses these to overlay click-to-unmark hotspots over
each chip so the user doesn't have to drag-select the exact text — a
single click on a red chip triggers an unmark.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

import pymupdf
from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services.phi_mapper import phi_map_session
from app.services.replacer import replace_session
from app.session import store

router = APIRouter()

logger = logging.getLogger(__name__)

_DEMO_DOCS_PDF = Path(__file__).resolve().parent.parent.parent.parent / "demo-docs" / "pdf"


class ChipRect(BaseModel):
    page: int          # 1-indexed
    pageWidth: float   # PDF page dimensions in points (for CSS scaling)
    pageHeight: float
    x0: float
    y0: float
    x1: float
    y1: float
    placeholder: str
    original: str
    entityType: str


class ChipsResponse(BaseModel):
    documentId: str
    variant: str
    chips: list[ChipRect]


@router.get("/pii/chips/{documentId}/{variant}", response_model=ChipsResponse)
async def chips_endpoint(documentId: str, variant: str) -> ChipsResponse:
    """Locate every PII chip on the given variant's rendered PDF.

    Works for both demo sessions (using the canonical chip-free PDF) and
    uploaded sessions. Returns page-relative rects in PDF-point units so
    the frontend can scale them to whatever CSS width the viewer uses.
    """
    if variant not in {"original", "transformed", "synthesized"}:
        raise error("DOCUMENT_NOT_FOUND", f"Unknown variant: {variant}", 404)
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)

    # Ensure replacements are populated.
    replace_session(session)
    phi_map_session(session)

    # Office formats (DOCX/XLSX) have no PDF-point coordinate space;
    # return an empty chip list so the frontend can hide the chip layer.
    # Phase 3 will add spatial editing for office formats.
    if session.source_format != "pdf":
        return ChipsResponse(documentId=documentId, variant=variant, chips=[])

    # Choose the source PDF to search. For all variants we search the
    # canonical session.pdf_bytes (chip-free for demo, the uploaded PDF
    # otherwise). The text positions are identical across variants so
    # the rects we return are valid for all three views.
    source_bytes = session.pdf_bytes

    chips: list[ChipRect] = []
    # Group OCR lines by page for O(1) per-entity lookup when the text
    # layer is empty (scanned PDFs).
    ocr_by_page: dict[int, list] = {}
    for line in session.ocr_lines:
        ocr_by_page.setdefault(line.page, []).append(line)

    doc = pymupdf.open(stream=source_bytes, filetype="pdf")
    try:
        for page_idx, page in enumerate(doc, start=1):
            w, h = page.rect.width, page.rect.height
            for r in session.replacements:
                if r.policy != "swap":
                    continue

                # Rect-only marks: emit directly at the declared page; skip search_for.
                if getattr(r, "rects", None):
                    for rm in r.rects:
                        if rm.page != page_idx:
                            continue
                        chips.append(ChipRect(
                            page=page_idx,
                            pageWidth=w,
                            pageHeight=h,
                            x0=float(rm.x0),
                            y0=float(rm.y0),
                            x1=float(rm.x1),
                            y1=float(rm.y1),
                            placeholder=r.placeholder,
                            original="",
                            entityType=r.entity_type,
                        ))
                    continue  # rect-only replacements don't also text-search

                if not r.original:
                    continue  # nothing to search and no rects
                try:
                    hits = page.search_for(r.original, quads=False)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("chips search_for failed (len=%d): %s", len(r.original), exc)
                    hits = []
                for rect in hits:
                    chips.append(ChipRect(
                        page=page_idx,
                        pageWidth=w,
                        pageHeight=h,
                        x0=float(rect.x0),
                        y0=float(rect.y0),
                        x1=float(rect.x1),
                        y1=float(rect.y1),
                        placeholder=r.placeholder,
                        original=r.original,
                        entityType=r.entity_type,
                    ))
                # Fallback: scanned PDFs have no text layer, so search_for
                # returns nothing. Use OCR-captured line boxes instead —
                # whole-line rect is fine for click-to-unmark.
                if not hits and ocr_by_page.get(page_idx):
                    for line in ocr_by_page[page_idx]:
                        if r.original in line.text:
                            chips.append(ChipRect(
                                page=page_idx,
                                pageWidth=w,
                                pageHeight=h,
                                x0=float(line.x0),
                                y0=float(line.y0),
                                x1=float(line.x1),
                                y1=float(line.y1),
                                placeholder=r.placeholder,
                                original=r.original,
                                entityType=r.entity_type,
                            ))
    finally:
        doc.close()

    # Dedupe overlapping chips: keep the LARGEST span covering each region
    # so clicking the chip unmarks the most specific entity.
    chips.sort(key=lambda c: (c.page, -((c.x1 - c.x0) * (c.y1 - c.y0))))
    deduped: list[ChipRect] = []
    for c in chips:
        covered = False
        for k in deduped:
            if k.page != c.page:
                continue
            # If c is entirely inside k, drop c.
            if (k.x0 <= c.x0 and k.y0 <= c.y0 and k.x1 >= c.x1 and k.y1 >= c.y1):
                covered = True
                break
        if not covered:
            deduped.append(c)

    return ChipsResponse(documentId=documentId, variant=variant, chips=deduped)
