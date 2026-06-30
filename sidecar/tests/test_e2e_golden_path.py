"""Golden-path E2E test suite: PRD success bar + core invariants.

Covers:
  * Full pipeline: upload (demo/acrobat) → extract → replace → synthesize → ask (SSE) → reveal
  * Core invariant: no raw PII ever reaches the mocked model (NFR-1 / trust boundary)
  * AC-5: same original value maps to the same placeholder throughout the document
  * AC-10: streamed /ask answer is restored to original values before delivery
  * Reveal endpoint: synthetic→original map is correct after the full pipeline
  * Timing canary: extract+replace+synthesize (model mocked) runs in well under 30s in CI

Design choices:
  * No real network, no real model — FakeClient is deterministic and inline.
  * Reuses conftest fixtures: claim_form_pdf, pii, ASGITransport pattern,
    FakeClient signature (stream_with_tools with forbidden_values kwarg).
  * The 30s ceiling is deliberately generous. The real pipeline on the demo PDF
    (Presidio + regex, no GLiNER) takes ~1-3s locally. The 30s headroom means
    the test will not flake on a loaded CI runner while still catching a
    catastrophic regression (e.g. an accidental network call, a blocking loop).
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PIPELINE_TIMING_CEILING_S = 30.0  # generous canary — NOT a benchmark


class _FakeLLM:
    """Mocked LLM that echoes every placeholder it sees back as-is.

    The reply is built from the PII fixture placeholders so the restorer
    can substitute them back to original values. PII guard assertions live
    in the caller so failure messages are test-scoped.
    """

    def __init__(self, captured_prompts: list[str]) -> None:
        self._captured = captured_prompts

    async def stream_with_tools(
        self,
        messages,
        *,
        model=None,
        tools=None,
        forbidden_values=None,
    ) -> AsyncIterator[object]:
        from app.services import llm_client as llm

        user_prompt = next(m["content"] for m in messages if m["role"] == "user")
        self._captured.append(user_prompt)
        # Echo every placeholder we know about — the restorer must map them
        # back to originals before the SSE answer reaches the caller.
        reply = (
            "Claim lodged by {{PERSON_1}} at {{ADDRESS_1}}. "
            "Account: {{ACCOUNT_1}}. Email: {{EMAIL_1}}. Phone: {{PHONE_1}}."
        )
        for i in range(0, len(reply), 8):
            yield llm.TextDelta(content=reply[i : i + 8])
        yield llm.StreamStop(finish_reason="stop")


# ---------------------------------------------------------------------------
# Test 1 — full golden path including synthesize + ask + reveal
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_golden_path_upload_extract_replace_synthesize_ask_reveal(
    claim_form_pdf: bytes,
    pii,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PRD success bar: upload → extract → replace → synthesize → ask → reveal.

    Asserts:
      a. The SSE answer from /ask is restored to original PII values (AC-10).
      b. The mocked LLM never received any raw PII value in its prompt (NFR-1).
      c. The /api/reveal endpoint returns a synthetic→original map that correctly
         maps every synthesized twin back to its original (reveal/restore invariant).
      d. The pipeline runs end-to-end using the "acrobat" demo slug.
    """
    from app.config import settings
    from app.services import llm_client as llm

    captured: list[str] = []
    monkeypatch.setattr(settings, "trusted_demo_token", "demo-token")
    monkeypatch.setattr(llm, "chat_client", _FakeLLM(captured))

    transport = ASGITransport(app=_get_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Upload with demo slug
        r = await client.post(
            "/api/upload",
            data={"demo_slug": "acrobat"},
            files={"file": ("claim.pdf", claim_form_pdf, "application/pdf")},
            headers={"x-cloak-demo-token": "demo-token"},
        )
        assert r.status_code == 200, r.text
        doc = r.json()["documentId"]
        assert r.json()["status"] == "uploaded"

        # 2. Extract
        r = await client.post("/api/extract", json={"documentId": doc})
        assert r.status_code == 200
        assert len(r.json()["segments"]) > 0

        # 3. Replace
        r = await client.post("/api/replace", json={"documentId": doc})
        assert r.status_code == 200
        assert r.json()["status"] == "replaced"
        transformed = r.json()["transformedText"]
        for value in pii.all_values():
            assert value not in transformed, (
                f"replace endpoint leaked '{value}' into transformed text"
            )

        # 4. Synthesize — this step populates synthesized_text and the
        #    placeholder_to_synthetic map that /ask will use for the Restorer.
        r = await client.post("/api/synthesize", json={"documentId": doc})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "synthesized"
        synthesized_text = body["synthesizedText"]
        # The synthesized text must not contain any raw PII (only synthetic twins).
        for value in pii.all_values():
            assert value not in synthesized_text, (
                f"synthesize endpoint leaked '{value}' into synthesized text"
            )

        # 5. Ask — SSE stream
        async with client.stream(
            "POST",
            "/api/ask",
            json={"documentId": doc, "question": "Summarise the claim."},
            timeout=30.0,
        ) as response:
            assert response.status_code == 200
            raw_sse = b""
            async for chunk in response.aiter_bytes():
                raw_sse += chunk

    sse_text = raw_sse.decode("utf-8")

    # (a) Restored answer contains original PII — AC-10.
    assert pii.person in sse_text, f"restored answer missing person: {sse_text[:500]}"
    assert pii.account in sse_text, f"restored answer missing account: {sse_text[:500]}"
    assert pii.email in sse_text, f"restored answer missing email: {sse_text[:500]}"
    assert pii.phone in sse_text, f"restored answer missing phone: {sse_text[:500]}"

    # (b) Trust boundary: LLM prompt had no raw PII — NFR-1.
    assert len(captured) >= 1, "FakeLLM was never called"
    for prompt in captured:
        for value in pii.all_values():
            assert value not in prompt, (
                f"TRUST BOUNDARY VIOLATION: '{value}' reached the LLM prompt"
            )

    # (c) Reveal endpoint returns a map that covers every original.
    async with AsyncClient(transport=ASGITransport(app=_get_app()), base_url="http://test") as client2:
        r = await client2.get(f"/api/reveal/{doc}")
    assert r.status_code == 200
    reveal_items = r.json()["items"]
    restored_originals = {item["original"] for item in reveal_items}
    # Every PII value in the fixture must appear in the reveal map.
    for value in pii.all_values():
        assert value in restored_originals, (
            f"reveal map missing original '{value}'; map={restored_originals}"
        )
    # No synthetic should equal its original (that would be a collision).
    for item in reveal_items:
        assert item["synthetic"] != item["original"], (
            f"synthetic twin equals original for '{item['original']}'"
        )


# ---------------------------------------------------------------------------
# Test 2 — AC-5: stable placeholder mapping end-to-end over HTTP
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ac5_stable_placeholder_mapping_end_to_end(
    claim_form_pdf: bytes,
    pii,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-5: the same raw value must map to the same placeholder across the document.

    The claim_form_pdf fixture deliberately embeds pii.person three times and
    pii.address twice. After replace, every occurrence must share one placeholder.
    We verify via the session store (which holds the full Replacement objects
    with original values) and the transformedText in the HTTP response.

    The /api/replace response omits the raw `original` field by design (it's
    trust-sensitive), so we read the session store directly — this is the same
    pattern used by test_trust_boundary.py.
    """
    from app.config import settings
    from app.session import store

    monkeypatch.setattr(settings, "trusted_demo_token", "demo-token")

    transport = ASGITransport(app=_get_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            data={"demo_slug": "acrobat"},
            files={"file": ("c.pdf", claim_form_pdf, "application/pdf")},
            headers={"x-cloak-demo-token": "demo-token"},
        )
        assert r.status_code == 200
        doc = r.json()["documentId"]

        await client.post("/api/extract", json={"documentId": doc})
        r = await client.post("/api/replace", json={"documentId": doc})
        assert r.status_code == 200
        transformed = r.json()["transformedText"]

    # Read the full Replacement objects (with original) from the session store.
    session = store.get(doc)
    assert session is not None

    # Build a map: original_value → set of placeholders assigned to it.
    original_to_placeholders: dict[str, set[str]] = {}
    for rep in session.replacements:
        original_to_placeholders.setdefault(rep.original, set()).add(rep.placeholder)

    # AC-5: every distinct original must have exactly ONE placeholder.
    multi_mapped = {
        orig: phs
        for orig, phs in original_to_placeholders.items()
        if len(phs) > 1
    }
    assert not multi_mapped, (
        f"AC-5 violation — originals mapped to multiple placeholders: {multi_mapped}"
    )

    # The person and address appear multiple times in the source (see conftest).
    # Confirm the transformed text no longer contains them.
    for value in (pii.person, pii.address):
        assert value not in transformed, (
            f"AC-5 violation — '{value}' still present in transformed text"
        )

    # The placeholder for each multi-occurrence value must appear at least twice
    # (once per occurrence) because the sweeper re-substitutes all occurrences.
    for value in (pii.person, pii.address):
        phs = original_to_placeholders.get(value, set())
        assert len(phs) == 1, (
            f"AC-5: '{value}' should have exactly one placeholder, got {phs}"
        )
        ph = next(iter(phs))
        count = transformed.count(ph)
        assert count >= 2, (
            f"AC-5: placeholder {ph!r} for multi-occurrence '{value}' "
            f"appears only {count} times in transformed text"
        )


# ---------------------------------------------------------------------------
# Test 3 — timing canary: pipeline completes well under 30s (no real model)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pipeline_timing_canary(
    claim_form_pdf: bytes,
    pii,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timing regression canary for the PRD 2-minute demo bar.

    Measures the in-process extract → replace → synthesize pipeline with the
    model mocked. A real demo adds ~1-30s of LLM latency on top; this test
    covers only the local pipeline that we fully control.

    Ceiling: 30s. Typical CI time: ~1-3s. The gap is intentional — this is a
    canary, not a benchmark. It will catch catastrophic regressions (accidental
    network call, blocking sleep, model download) without being fragile to
    normal CI load variance.
    """
    from app.config import settings
    from app.services import llm_client as llm

    monkeypatch.setattr(settings, "trusted_demo_token", "demo-token")
    # Null LLM — synthesize doesn't call the model, but guard it anyway.
    monkeypatch.setattr(llm, "chat_client", _FakeLLM([]))

    transport = ASGITransport(app=_get_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            data={"demo_slug": "acrobat"},
            files={"file": ("c.pdf", claim_form_pdf, "application/pdf")},
            headers={"x-cloak-demo-token": "demo-token"},
        )
        assert r.status_code == 200
        doc = r.json()["documentId"]

        start = time.perf_counter()

        r = await client.post("/api/extract", json={"documentId": doc})
        assert r.status_code == 200

        r = await client.post("/api/replace", json={"documentId": doc})
        assert r.status_code == 200

        r = await client.post("/api/synthesize", json={"documentId": doc})
        assert r.status_code == 200

        elapsed = time.perf_counter() - start

    assert elapsed < _PIPELINE_TIMING_CEILING_S, (
        f"Pipeline timing canary: extract+replace+synthesize took {elapsed:.2f}s "
        f"— exceeded {_PIPELINE_TIMING_CEILING_S}s ceiling. "
        "Likely cause: accidental blocking call or model download."
    )


# ---------------------------------------------------------------------------
# Test 4 — reveal/restore round-trip: synthetic twins restore to originals
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reveal_restore_round_trip(
    claim_form_pdf: bytes,
    pii,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the full pipeline, the /api/reveal map correctly inverts synthesis.

    For every replacement produced by /replace, the /reveal endpoint must
    return a (synthetic, original) pair where:
      * synthetic != original  (collision check)
      * original is a known PII value from the fixture
      * applying the map to synthesized_text restores the original value
    """
    from app.config import settings

    monkeypatch.setattr(settings, "trusted_demo_token", "demo-token")

    transport = ASGITransport(app=_get_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            data={"demo_slug": "acrobat"},
            files={"file": ("c.pdf", claim_form_pdf, "application/pdf")},
            headers={"x-cloak-demo-token": "demo-token"},
        )
        assert r.status_code == 200
        doc = r.json()["documentId"]

        await client.post("/api/extract", json={"documentId": doc})
        await client.post("/api/replace", json={"documentId": doc})

        r = await client.post("/api/synthesize", json={"documentId": doc})
        assert r.status_code == 200
        synthesized_text = r.json()["synthesizedText"]

        r = await client.get(f"/api/reveal/{doc}")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) > 0, "reveal map is empty after synthesize"

    # Build the synthetic→original map from the reveal response.
    synth_to_original: dict[str, str] = {
        item["synthetic"]: item["original"] for item in items
    }

    # No synthetic should equal its original.
    for synth, orig in synth_to_original.items():
        assert synth != orig, f"twin equals original: {orig!r}"

    # Applying the map to synthesized_text must restore known originals.
    restored = synthesized_text
    for synth, orig in synth_to_original.items():
        restored = restored.replace(synth, orig)

    for value in pii.all_values():
        assert value in restored, (
            f"reveal/restore round-trip failed: '{value}' not found after applying map.\n"
            f"synthesized_text snippet: {synthesized_text[:300]}"
        )


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------


def _get_app():
    """Return the FastAPI app instance. Imported lazily so monkeypatches
    on settings/services applied before this call take effect."""
    from app.main import app
    return app
