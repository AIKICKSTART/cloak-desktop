"""Per-format dispatch for extract + render.

The Replacer is pure-text; PII detection is pure-text; the trust
boundary lives at the LLM client. The only places that need to know
the source format are extract (which produces Segments) and the
variant renderer (which produces preview bytes). This module is the
single dispatch point so route handlers don't grow per-format
branches.
"""

from __future__ import annotations

from app.services import (
    docx_extract,
    docx_renderer,
    pdf_extract,
    variant_renderer,
    xlsx_extract,
    xlsx_renderer,
)
from app.session import OcrLine, Segment, Session, SourceFormat

_PREVIEW_MIME: dict[SourceFormat, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def preview_mime(fmt: SourceFormat) -> str:
    return _PREVIEW_MIME[fmt]


def extract(session: Session) -> tuple[list[Segment], list[OcrLine]]:
    """Returns (segments, ocr_lines). Office formats have no OCR lines."""
    fmt = session.source_format
    if fmt == "pdf":
        return pdf_extract.extract(session.pdf_bytes)
    if fmt == "docx":
        return docx_extract.extract(session.pdf_bytes), []
    if fmt == "xlsx":
        return xlsx_extract.extract(session.pdf_bytes), []
    raise ValueError(f"unsupported source_format: {fmt}")


def render_variant(
    session: Session,
    mapping: dict[str, str],
    *,
    variant: str,
) -> bytes:
    """Render preview bytes for the given variant.

    For PDF we route through the existing variant_renderer (which knows
    about chip overlays for the original variant). For office formats
    the original variant returns the source bytes unchanged.
    """
    fmt = session.source_format
    if fmt == "pdf":
        if variant == "original":
            originals = [
                r.original for r in session.replacements
                if r.policy == "swap" and r.original
            ]
            return variant_renderer.render_original_with_chips(
                session.pdf_bytes, originals,
            ).pdf_bytes
        return variant_renderer.render_variant(
            session.pdf_bytes, mapping, variant=variant,
        ).pdf_bytes
    if fmt == "docx":
        return docx_renderer.render(session.pdf_bytes, mapping, variant=variant)
    if fmt == "xlsx":
        return xlsx_renderer.render(session.pdf_bytes, mapping, variant=variant)
    raise ValueError(f"unsupported source_format: {fmt}")
