"""Artifact-response hardening tests (audit S20).

Agent-authored canvas artifacts are steerable by document-borne prompt
injection. Served inline at the app origin without nosniff/Content-Disposition,
a malicious ``summary.html`` could execute script and read the local reveal map.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


async def _new_session(client: AsyncClient, claim_form_pdf: bytes) -> str:
    r = await client.post(
        "/api/upload",
        files={"file": ("claim-form.pdf", claim_form_pdf, "application/pdf")},
    )
    assert r.status_code == 200
    return r.json()["documentId"]


@pytest.mark.asyncio
async def test_html_artifact_is_nosniff_and_attachment(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _new_session(client, claim_form_pdf)
        await client.post(
            f"/api/canvas/{doc}/write",
            json={"documentId": doc, "filename": "summary.html",
                  "content": "<script>fetch('/api/reveal/'+document.location)</script>"},
        )
        r = await client.get(f"/api/canvas/{doc}/summary.html")
        assert r.status_code == 200
        assert r.headers["x-content-type-options"] == "nosniff"
        # Must not render inline at the app origin.
        assert r.headers["content-disposition"].startswith("attachment")
        assert "summary.html" in r.headers["content-disposition"]


@pytest.mark.asyncio
async def test_svg_artifact_forced_to_attachment(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _new_session(client, claim_form_pdf)
        await client.post(
            f"/api/canvas/{doc}/write",
            json={"documentId": doc, "filename": "chart.svg",
                  "content": "<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>"},
        )
        r = await client.get(f"/api/canvas/{doc}/chart.svg")
        assert r.status_code == 200
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["content-disposition"].startswith("attachment")


@pytest.mark.asyncio
async def test_benign_artifact_keeps_nosniff_without_attachment(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _new_session(client, claim_form_pdf)
        await client.post(
            f"/api/canvas/{doc}/write",
            json={"documentId": doc, "filename": "notes.txt", "content": "hello"},
        )
        r = await client.get(f"/api/canvas/{doc}/notes.txt")
        assert r.status_code == 200
        assert r.headers["x-content-type-options"] == "nosniff"
        # Non-active content (e.g. txt/png) can still preview inline.
        assert "content-disposition" not in r.headers
