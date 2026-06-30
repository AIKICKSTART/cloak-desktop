"""Serve variant document bytes (PDF / DOCX / XLSX).

Single path: every session renders variants through ``format_adapter``
and caches the bytes on ``session.rendered_variants``. /api/synthesize
eagerly pre-renders all three for the PDF path; office formats are
rendered on demand (cheap — no font handling).
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import Response

from app.errors import error
from app.services import format_adapter, variant_renderer
from app.services.phi_mapper import phi_map_session
from app.services.replacer import replace_session
from app.session import store

logger = logging.getLogger(__name__)

router = APIRouter()

Variant = Literal["original", "transformed", "synthesized"]
_VALID: set[str] = {"original", "transformed", "synthesized"}


@router.get("/pdf-variant/{documentId}/{variant}")
async def variant_endpoint(documentId: str, variant: str) -> Response:
    if variant not in _VALID:
        raise error("DOCUMENT_NOT_FOUND", f"Unknown variant: {variant}", 404)
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)

    # Safety net: ensure replacements + synthesis exist if /api/synthesize
    # didn't run before this fetch.
    replace_session(session)
    if variant == "synthesized":
        phi_map_session(session)

    media_type = format_adapter.preview_mime(session.source_format)

    cache = session.rendered_variants
    if variant in cache:
        return Response(
            content=cache[variant],
            media_type=media_type,
            headers={"cache-control": "no-store"},
        )

    mapping: dict[str, str] = {}
    if variant != "original":
        mapping = variant_renderer.build_mapping(session, variant=variant)

    try:
        out = format_adapter.render_variant(
            session, mapping, variant=variant,
        )
    except Exception as exc:
        logger.exception(
            "render_variant failed for doc=%s variant=%s mapping_size=%d",
            documentId, variant, len(mapping),
        )
        raise error(
            "REPLACEMENT_FAILED",
            "Variant rendering failed; see sidecar log for the traceback.",
            500,
        ) from exc

    cache[variant] = out
    logger.info(
        "variant rendered doc=%s variant=%s fmt=%s mapping=%d bytes=%d",
        documentId, variant, session.source_format, len(mapping), len(out),
    )
    return Response(
        content=out,
        media_type=media_type,
        headers={"cache-control": "no-store"},
    )
