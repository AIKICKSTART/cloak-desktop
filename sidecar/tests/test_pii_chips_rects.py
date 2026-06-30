"""pii_chips route must emit chip rects for rect-only Replacements.

A manually drawn rectangle has ``original=""`` and a non-empty ``rects``
list. The existing loop short-circuits on ``not r.original``, so without
the rect branch these replacements produce no chips — the overlay doesn't
render and the click-to-unmark hotspot is missing.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


async def _seed_session(client, claim_form_pdf: bytes) -> str:
    """Upload a PDF and return document_id (mirrors test_routes.py helper)."""
    r = await client.post(
        "/api/upload",
        files={"file": ("x.pdf", claim_form_pdf, "application/pdf")},
    )
    assert r.status_code == 200
    return r.json()["documentId"]


@pytest.mark.asyncio
async def test_chips_endpoint_emits_rect_only_marks(claim_form_pdf: bytes) -> None:
    """GET /api/pii/chips/{documentId}/original must include a chip for every
    rect-only Replacement (those created by POST /api/pii/mark-rect)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _seed_session(client, claim_form_pdf)

        # Draw a rectangle on page 1.
        mark_resp = await client.post("/api/pii/mark-rect", json={
            "documentId": document_id,
            "page": 1,
            "x0": 12.0, "y0": 34.0, "x1": 56.0, "y1": 78.0,
        })
        assert mark_resp.status_code == 200
        placeholder = mark_resp.json()["placeholder"]

        # Fetch chips — the manually drawn rect must appear as a chip.
        chips_resp = await client.get(f"/api/pii/chips/{document_id}/original")
        assert chips_resp.status_code == 200
        chips = chips_resp.json()["chips"]

        matching = [c for c in chips if c["placeholder"] == placeholder]
        assert len(matching) == 1, (
            f"Expected 1 chip for {placeholder!r}; got "
            f"{[c['placeholder'] for c in chips]}"
        )
        c = matching[0]
        assert c["page"] == 1
        assert (c["x0"], c["y0"], c["x1"], c["y1"]) == (12.0, 34.0, 56.0, 78.0)
        assert c["original"] == ""
        assert c["entityType"] == "custom"
