"""Phase 0 regression test: chip overlays must appear on scanned PDFs.

Scanned PDFs have no text layer, so ``page.search_for`` returns nothing.
The chip endpoint must fall back to OCR-captured line boxes stored on
the session, otherwise the user sees no labels on Original/Transformed/
Synthesized previews even though the detector found N entities.
"""

from __future__ import annotations

import asyncio

from app.routes.pii_chips import chips_endpoint
from app.session import OcrLine, Replacement, Segment, Session, store


def test_chip_endpoint_falls_back_to_ocr_lines_when_text_layer_empty(
    claim_form_pdf: bytes,
) -> None:
    """When ``page.search_for`` finds nothing AND ``session.ocr_lines`` is
    populated, chips must be emitted from the OCR line rects.

    We simulate a scanned PDF by populating ``ocr_lines`` with a synthetic
    line whose text contains a value that won't be in the text-layer of
    the fixture PDF — so ``search_for`` returns ``[]`` for it. The OCR
    fallback must still produce a chip for that entity.
    """
    session = Session(
        document_id="doc_ocr_test",
        filename="scan.pdf",
        pdf_bytes=claim_form_pdf,
    )
    # Pre-populate replacement state so ``replace_session`` short-circuits
    # via its idempotency guard (transformed_text already set).
    session.transformed_text = "{{PERSON_99}} signed the form"
    session.synthesized_text = session.transformed_text
    session.segments = [
        Segment(segment_id="seg_1_ocr_1", type="paragraph", text="OCR-only content")
    ]
    session.replacements = [
        Replacement(
            placeholder="{{PERSON_99}}",
            entity_type="PERSON",
            original="Yvonne Quincebelle-Vortimerson",  # not in text layer
            confidence=0.95,
            source="model",
            policy="swap",
        )
    ]
    session.ocr_lines = [
        OcrLine(
            page=1,
            x0=72.0,
            y0=100.0,
            x1=320.0,
            y1=120.0,
            text="Yvonne Quincebelle-Vortimerson signed the form",
        )
    ]
    store._sessions[session.document_id] = session  # noqa: SLF001
    try:
        resp = asyncio.run(chips_endpoint(session.document_id, "original"))
    finally:
        del store._sessions[session.document_id]

    assert resp.documentId == session.document_id
    matching = [c for c in resp.chips if c.placeholder == "{{PERSON_99}}"]
    assert len(matching) == 1, (
        "Expected exactly one chip from the OCR fallback; got "
        f"{[c.placeholder for c in resp.chips]}"
    )
    chip = matching[0]
    assert chip.page == 1
    assert (chip.x0, chip.y0, chip.x1, chip.y1) == (72.0, 100.0, 320.0, 120.0)
    assert chip.original == "Yvonne Quincebelle-Vortimerson"
    assert chip.entityType == "PERSON"


def test_chip_endpoint_skips_ocr_fallback_when_text_layer_hits(
    claim_form_pdf: bytes, pii
) -> None:  # type: ignore[no-untyped-def]
    """When ``search_for`` succeeds, do NOT also emit OCR-fallback chips
    for the same entity (would double-count)."""
    session = Session(
        document_id="doc_text_layer_test",
        filename="text.pdf",
        pdf_bytes=claim_form_pdf,
    )
    session.transformed_text = "transformed"
    session.synthesized_text = "synth"
    session.segments = [
        Segment(segment_id="seg_1_1", type="paragraph", text=pii.person)
    ]
    session.replacements = [
        Replacement(
            placeholder="{{PERSON_1}}",
            entity_type="PERSON",
            original=pii.person,  # John Smith — IS in the text layer
            confidence=0.99,
            source="rule",
            policy="swap",
        )
    ]
    # OCR line that ALSO contains the same text — should be ignored
    # because search_for finds it in the text layer.
    session.ocr_lines = [
        OcrLine(page=1, x0=0.0, y0=0.0, x1=999.0, y1=999.0, text=pii.person)
    ]
    store._sessions[session.document_id] = session  # noqa: SLF001
    try:
        resp = asyncio.run(chips_endpoint(session.document_id, "original"))
    finally:
        del store._sessions[session.document_id]

    matching = [c for c in resp.chips if c.placeholder == "{{PERSON_1}}"]
    assert len(matching) >= 1
    # No chip should have the synthetic OCR-fallback rect (0,0,999,999).
    bogus = [c for c in matching if c.x1 == 999.0 and c.y1 == 999.0]
    assert not bogus, "OCR fallback fired despite text-layer hit — would double-count"
