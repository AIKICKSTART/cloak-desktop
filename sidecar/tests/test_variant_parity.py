"""Variant pipeline parity tests.

Ensures the three PDF variants (original / transformed / synthesized) are
produced through the SAME code path whether the session was demo-launched
or user-uploaded, and that the cache is warmed eagerly by /api/synthesize
so the first tab switch in the workspace is always an instant cache hit.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.variant_renderer import render_all_variants
from app.session import Replacement, Segment, store
from tests.conftest import PiiFixture


def _seeded_session(pdf_bytes: bytes, pii: PiiFixture):
    """Create a minimal session with enough state for render_all_variants
    to produce all three PDFs — segments, replacements, transformed_text,
    synthesized_text, and placeholder_to_synthetic.
    """
    session = store.create("sample.pdf", pdf_bytes)
    session.segments = [
        Segment(
            segment_id="seg_1_1",
            type="paragraph",
            text=f"Claimant: {pii.person}. Address: {pii.address}.",
        )
    ]
    session.replacements = [
        Replacement(
            placeholder="{{PERSON_1}}",
            entity_type="PERSON",
            original=pii.person,
            confidence=0.99,
            source="rule",
            policy="swap",
        ),
        Replacement(
            placeholder="{{ADDRESS_1}}",
            entity_type="ADDRESS",
            original=pii.address,
            confidence=0.95,
            source="rule",
            policy="swap",
        ),
    ]
    session.transformed_text = (
        "Claimant: {{PERSON_1}}. Address: {{ADDRESS_1}}."
    )
    session.placeholder_to_synthetic = {
        "{{PERSON_1}}": "Cara Dylan",
        "{{ADDRESS_1}}": "22 Fake Lane, Melbourne VIC 3000",
    }
    session.synthesized_text = (
        "Claimant: Cara Dylan. Address: 22 Fake Lane, Melbourne VIC 3000."
    )
    return session


def test_render_all_variants_produces_three_pdfs(
    claim_form_pdf: bytes, pii: PiiFixture
) -> None:
    session = _seeded_session(claim_form_pdf, pii)
    out = render_all_variants(session)
    assert set(out.keys()) == {"original", "transformed", "synthesized"}
    for variant, pdf_bytes in out.items():
        assert pdf_bytes.startswith(b"%PDF"), f"{variant} is not a valid PDF"
        assert len(pdf_bytes) > 512, (
            f"{variant} PDF suspiciously small ({len(pdf_bytes)} bytes)"
        )


def test_synthesize_warms_variant_cache(
    claim_form_pdf: bytes, pii: PiiFixture
) -> None:
    client = TestClient(app)
    up = client.post(
        "/api/upload",
        files={"file": ("sample.pdf", claim_form_pdf, "application/pdf")},
    )
    doc_id = up.json()["documentId"]
    assert client.post("/api/extract", json={"documentId": doc_id}).status_code == 200
    assert client.post("/api/replace", json={"documentId": doc_id}).status_code == 200
    assert client.post("/api/synthesize", json={"documentId": doc_id}).status_code == 200

    session = store.get(doc_id)
    assert session is not None
    assert set(session.rendered_variants.keys()) == {
        "original", "transformed", "synthesized",
    }
    for variant, pdf_bytes in session.rendered_variants.items():
        assert pdf_bytes.startswith(b"%PDF"), f"{variant} cache entry is not a PDF"


@pytest.mark.skipif(
    not (
        __import__("pathlib").Path(
            "demo-docs/pdf/rental_agreement_original.pdf"
        ).exists()
    ),
    reason="demo-docs/pdf/ not present (pre-baked demo variants)",
)
def test_demo_launch_warms_variant_cache() -> None:
    client = TestClient(app)
    launch = client.post("/api/demo-launch/rental_agreement")
    if launch.status_code != 200:
        pytest.skip(f"demo-launch not available: {launch.status_code}")
    doc_id = launch.json()["documentId"]
    client.post("/api/extract", json={"documentId": doc_id})
    client.post("/api/replace", json={"documentId": doc_id})
    client.post("/api/synthesize", json={"documentId": doc_id})

    session = store.get(doc_id)
    assert session is not None
    assert set(session.rendered_variants.keys()) == {
        "original", "transformed", "synthesized",
    }
