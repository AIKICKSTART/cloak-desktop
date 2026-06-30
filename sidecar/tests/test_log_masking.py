"""S10 / S11 / S29 — raw original values must never appear in log output.

Every log site that previously interpolated a raw original (%r of the
user-selected text, the search_for needle, the unmark original) must now
emit non-reversible metadata (length) only.
"""

from __future__ import annotations

import logging

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient

RAW = "Sensitive Original 9912"


def _raise_search(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
    raise RuntimeError("search_for boom")


@pytest.mark.asyncio
async def test_pii_mark_and_unmark_do_not_log_raw_value(
    caplog: pytest.LogCaptureFixture, claim_form_pdf: bytes,
) -> None:
    """S10: manual mark/unmark log lines must carry length, not the value."""
    from app.main import app
    from app.session import store

    session = store.create("t.pdf", claim_form_pdf)
    transport = ASGITransport(app=app)
    with caplog.at_level(logging.INFO, logger="app.routes.pii_mark"):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post("/api/pii/mark", json={
                "documentId": session.document_id,
                "text": RAW,
                "entityType": "person",
            })
            assert r.status_code == 200
            r2 = await client.post("/api/pii/unmark", json={
                "documentId": session.document_id,
                "original": RAW,
            })
            assert r2.status_code == 200

    assert "manual PII mark" in caplog.text  # the log line still fires
    assert "manual PII unmark" in caplog.text
    assert RAW not in caplog.text


def test_variant_renderer_masks_needle_on_search_failure(
    caplog: pytest.LogCaptureFixture,
    claim_form_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S11 site 1: render_variant's search_for failure log."""
    from app.services import variant_renderer

    monkeypatch.setattr(pymupdf.Page, "search_for", _raise_search)
    with caplog.at_level(logging.WARNING, logger="app.services.variant_renderer"):
        variant_renderer.render_variant(
            claim_form_pdf, {RAW: "{{PERSON_1}}"}, variant="transformed",
        )
    assert "search_for failed" in caplog.text
    assert RAW not in caplog.text


def test_original_chips_renderer_masks_needle_on_search_failure(
    caplog: pytest.LogCaptureFixture,
    claim_form_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S11 site 2: render_original_with_chips' search_for failure log."""
    from app.services import variant_renderer

    monkeypatch.setattr(pymupdf.Page, "search_for", _raise_search)
    with caplog.at_level(logging.WARNING, logger="app.services.variant_renderer"):
        variant_renderer.render_original_with_chips(claim_form_pdf, [RAW])
    assert "search_for failed" in caplog.text
    assert RAW not in caplog.text


def test_pdf_editor_masks_needle_on_search_failure(
    caplog: pytest.LogCaptureFixture,
    claim_form_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S29: pdf_editor._find_pii_rects DEBUG log."""
    from app.services import pdf_editor
    from app.session import Replacement

    monkeypatch.setattr(pymupdf.Page, "search_for", _raise_search)
    reps = [Replacement(
        placeholder="{{PERSON_1}}", entity_type="person",
        original=RAW, confidence=1.0, source="rule",
    )]
    with caplog.at_level(logging.DEBUG, logger="app.services.pdf_editor"):
        pdf_editor._find_pii_rects(claim_form_pdf, reps, [], "all")
    assert "search_for failed" in caplog.text
    assert RAW not in caplog.text


@pytest.mark.asyncio
async def test_pii_chips_masks_needle_on_search_failure(
    caplog: pytest.LogCaptureFixture,
    claim_form_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S29: chips endpoint DEBUG log."""
    from app.main import app
    from app.session import Replacement, store

    session = store.create("t.pdf", claim_form_pdf)
    session.replacements.append(Replacement(
        placeholder="{{PERSON_1}}", entity_type="person",
        original=RAW, confidence=1.0, source="manual",
    ))
    # Pre-populate so the route's replace_session call short-circuits.
    session.transformed_text = "{{PERSON_1}}"

    monkeypatch.setattr(pymupdf.Page, "search_for", _raise_search)
    transport = ASGITransport(app=app)
    with caplog.at_level(logging.DEBUG, logger="app.routes.pii_chips"):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.get(f"/api/pii/chips/{session.document_id}/transformed")
            assert r.status_code == 200
    assert "chips search_for failed" in caplog.text
    assert RAW not in caplog.text
