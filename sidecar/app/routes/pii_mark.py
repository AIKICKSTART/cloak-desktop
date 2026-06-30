"""Manual PII marking.

When L1+L2+L3 miss an entity, the user selects it in the PDF viewer and
posts the selected text here. We append a new :class:`Replacement` to the
session, regenerate synthetic twins, and invalidate any cached variant
renders so the next tab fetch rebuilds with the new mark included.

This is the fallback path for anything the automated pipeline didn't catch,
per the trust-boundary story: the LLM detector is best-effort; the human
remains the last reviewer.
"""

from __future__ import annotations

import logging

import pymupdf
from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services.phi_mapper import generate_synthetic, phi_map_session
from app.session import Replacement, RectMark, store

router = APIRouter()

logger = logging.getLogger(__name__)


class MarkRequest(BaseModel):
    documentId: str
    text: str
    entityType: str | None = None  # e.g. "person", "email" — defaults to "identifier"


class MarkResponse(BaseModel):
    documentId: str
    placeholder: str
    entityType: str
    synthetic: str
    totalReplacements: int


@router.post("/pii/mark", response_model=MarkResponse)
async def mark_endpoint(body: MarkRequest) -> MarkResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)

    text = body.text.strip()
    if len(text) < 2:
        raise error("VALIDATION_ERROR", "Selected text is too short to mark.", 400)

    entity_type = (body.entityType or "identifier").lower()

    # If this text is already a registered replacement, short-circuit.
    for r in session.replacements:
        if r.original == text:
            return MarkResponse(
                documentId=session.document_id,
                placeholder=r.placeholder,
                entityType=r.entity_type,
                synthetic=session.placeholder_to_synthetic.get(r.placeholder, r.placeholder),
                totalReplacements=len(session.replacements),
            )

    # Mint a placeholder using the session's existing counter scheme.
    count = session.type_counters.get(entity_type, 0) + 1
    session.type_counters[entity_type] = count
    placeholder = f"{{{{{entity_type.upper()}_{count}}}}}"

    # Flip custom_edits so variant endpoint switches to live rendering
    # (demo sessions otherwise keep serving pre-built PDFs).
    session.custom_edits = True

    session.value_to_placeholder[_canonicalize(text)] = placeholder
    session.replacements.append(Replacement(
        placeholder=placeholder,
        entity_type=entity_type,
        original=text,
        confidence=1.0,
        source="manual",
        policy="swap",
    ))

    # Generate the synthetic twin immediately so the Synthesized tab
    # reflects the new mark on the next fetch.
    synthetic = generate_synthetic(
        entity_type, text, session_id=session.document_id,
    )
    session.placeholder_to_synthetic[placeholder] = synthetic

    # Invalidate every cached variant render — they no longer reflect
    # the updated replacement list.
    session.rendered_variants.clear()
    # Force transformed_text re-derivation on next replace_session call.
    session.transformed_text = ""
    session.synthesized_text = ""

    # Idempotent: rebuild transformed_text + full synth map.
    from app.services.replacer import replace_session  # noqa: PLC0415
    replace_session(session)
    phi_map_session(session)

    # Never log the raw selected value — length only (trust boundary).
    logger.info(
        "manual PII mark doc=%s len=%d type=%s placeholder=%s",
        body.documentId, len(text), entity_type, placeholder,
    )

    return MarkResponse(
        documentId=session.document_id,
        placeholder=placeholder,
        entityType=entity_type,
        synthetic=synthetic,
        totalReplacements=len(session.replacements),
    )


def _canonicalize(value: str) -> str:
    return " ".join(value.lower().split())


class MarkRectRequest(BaseModel):
    documentId: str
    page: int                               # 1-indexed
    x0: float
    y0: float
    x1: float
    y1: float


class MarkRectResponse(BaseModel):
    documentId: str
    placeholder: str
    totalReplacements: int


@router.post("/pii/mark-rect", response_model=MarkRectResponse)
async def mark_rect_endpoint(body: MarkRectRequest) -> MarkRectResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)

    if body.x0 >= body.x1 or body.y0 >= body.y1:
        raise error(
            "REPLACEMENT_FAILED",
            "Rect coords must satisfy x0 < x1 and y0 < y1.",
            400,
        )
    if body.x0 < 0 or body.y0 < 0:
        raise error("REPLACEMENT_FAILED", "Rect coords must be non-negative.", 400)

    # Validate page + mediabox fit by opening the source PDF once.
    try:
        doc = pymupdf.open(stream=session.pdf_bytes, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise error(
            "REPLACEMENT_FAILED",
            f"Could not open session PDF to validate rect: {exc}",
            400,
        )
    try:
        if body.page < 1 or body.page > doc.page_count:
            raise error(
                "REPLACEMENT_FAILED",
                f"Page {body.page} out of range (document has {doc.page_count}).",
                400,
            )
        page_rect = doc[body.page - 1].rect
        if body.x1 > page_rect.width + 1e-3 or body.y1 > page_rect.height + 1e-3:
            raise error(
                "REPLACEMENT_FAILED",
                f"Rect extends beyond page mediabox "
                f"({page_rect.width:.1f} x {page_rect.height:.1f}).",
                400,
            )
    finally:
        doc.close()

    count = session.type_counters.get("custom", 0) + 1
    session.type_counters["custom"] = count
    placeholder = f"{{{{CUSTOM_{count}}}}}"

    session.replacements.append(Replacement(
        placeholder=placeholder,
        entity_type="custom",
        original="",
        confidence=1.0,
        source="manual",
        policy="swap",
        rects=[RectMark(
            page=body.page,
            x0=body.x0, y0=body.y0,
            x1=body.x1, y1=body.y1,
        )],
    ))

    session.custom_edits = True
    session.rendered_variants.clear()

    logger.info(
        "manual PII mark-rect doc=%s page=%d coords=(%.1f,%.1f,%.1f,%.1f) placeholder=%s",
        body.documentId, body.page, body.x0, body.y0, body.x1, body.y1, placeholder,
    )

    return MarkRectResponse(
        documentId=session.document_id,
        placeholder=placeholder,
        totalReplacements=len(session.replacements),
    )


class UnmarkRectRequest(BaseModel):
    documentId: str
    placeholder: str


class UnmarkRectResponse(BaseModel):
    documentId: str
    removed: int
    totalReplacements: int


@router.post("/pii/unmark-rect", response_model=UnmarkRectResponse)
async def unmark_rect_endpoint(body: UnmarkRectRequest) -> UnmarkRectResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)

    kept: list = []
    removed = 0
    for r in session.replacements:
        if r.placeholder == body.placeholder and r.rects:
            removed += 1
            # Drop any derived placeholder-map entries too — mirrors
            # unmark_endpoint. {{CUSTOM_N}} never hits transformed_text,
            # but keeping the symmetry avoids a future leak surprise.
            session.placeholder_to_synthetic.pop(r.placeholder, None)
            continue
        kept.append(r)
    session.replacements = kept

    if removed == 0:
        raise error(
            "DOCUMENT_NOT_FOUND",
            f"No rect-mark with placeholder {body.placeholder!r}.",
            404,
        )

    session.custom_edits = True
    session.rendered_variants.clear()

    logger.info(
        "manual PII unmark-rect doc=%s placeholder=%s removed=%d",
        body.documentId, body.placeholder, removed,
    )
    return UnmarkRectResponse(
        documentId=session.document_id,
        removed=removed,
        totalReplacements=len(session.replacements),
    )


class UnmarkRequest(BaseModel):
    documentId: str
    placeholder: str | None = None
    original: str | None = None


class UnmarkResponse(BaseModel):
    documentId: str
    removed: int
    totalReplacements: int


@router.post("/pii/unmark", response_model=UnmarkResponse)
async def unmark_endpoint(body: UnmarkRequest) -> UnmarkResponse:
    """Remove a replacement from the session.

    Caller supplies either ``placeholder`` (preferred — exact match on
    ``{{TYPE_N}}``) or ``original`` text. Invalidates the cached variant
    renders so the next tab fetch rebuilds without the unmarked entity.
    """
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    if not body.placeholder and not body.original:
        raise error(
            "VALIDATION_ERROR",
            "Provide either placeholder or original to unmark.",
            400,
        )

    placeholder = body.placeholder
    original = body.original
    kept: list = []
    removed = 0
    removed_originals: set[str] = set()
    for r in session.replacements:
        match = (
            (placeholder and r.placeholder == placeholder)
            or (original and r.original == original)
        )
        if match:
            removed += 1
            removed_originals.add(r.original)
            # Drop any derived synthetic + placeholder-map entries too.
            session.placeholder_to_synthetic.pop(r.placeholder, None)
            session.value_to_placeholder.pop(_canonicalize(r.original), None)
            continue
        kept.append(r)
    session.replacements = kept

    if removed == 0:
        raise error(
            "DOCUMENT_NOT_FOUND",
            "No matching replacement to unmark.",
            404,
        )

    # Flip custom_edits so variant endpoint switches to live rendering.
    session.custom_edits = True

    # Invalidate cached variants + transformed/synthesized texts so the
    # next fetch rebuilds without the removed entity.
    session.rendered_variants.clear()
    session.transformed_text = ""
    session.synthesized_text = ""

    # Idempotent: rebuild transformed_text + (any missing) synth twins.
    from app.services.phi_mapper import phi_map_session  # noqa: PLC0415
    from app.services.replacer import replace_session  # noqa: PLC0415
    replace_session(session)
    phi_map_session(session)

    # ``original`` is a raw value — log its length only (trust boundary).
    logger.info(
        "manual PII unmark doc=%s placeholder=%r original_len=%d count=%d",
        body.documentId, placeholder, len(original) if original else 0, removed,
    )

    return UnmarkResponse(
        documentId=session.document_id,
        removed=removed,
        totalReplacements=len(session.replacements),
    )
