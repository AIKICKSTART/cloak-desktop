"""S12 — minimax_media must run the outbound trust-boundary scan
(the same gate the /ask path uses, with the session's authoritative
forbidden originals) before ANY remote send, and fail closed.
"""

from __future__ import annotations

import pytest

from app.services import minimax_media
from app.services.llm_client import TrustBoundaryViolation
from app.session import Replacement, store


def _session_with_swap(original: str):
    session = store.create("t.pdf", b"%PDF-1.4 junk")
    session.replacements.append(Replacement(
        placeholder="{{PERSON_1}}", entity_type="person",
        original=original, confidence=1.0, source="rule", policy="swap",
    ))
    return session


@pytest.mark.asyncio
@pytest.mark.parametrize("generate", [
    minimax_media.generate_image,
    minimax_media.generate_music,
    minimax_media.generate_video,
])
async def test_generate_blocks_prompt_containing_raw_original(
    monkeypatch: pytest.MonkeyPatch, generate,
) -> None:
    # The gate must fire before the API-key lookup / any HTTP call —
    # if _api_key were reached this sentinel would let the call proceed.
    monkeypatch.setattr(minimax_media, "_api_key", lambda: "must-never-be-read")
    session = _session_with_swap("Jane Citizen")
    with pytest.raises(TrustBoundaryViolation):
        await generate(session.document_id, "A poster starring Jane Citizen")


@pytest.mark.asyncio
async def test_generate_clean_prompt_passes_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A prompt without any forbidden original passes the gate and only
    then reaches the key lookup (None here → clean ok=False, no HTTP)."""
    monkeypatch.setattr(minimax_media, "_api_key", lambda: None)
    session = _session_with_swap("Jane Citizen")
    result = await minimax_media.generate_image(
        session.document_id, "A calm corporate poster with abstract shapes",
    )
    assert result.ok is False
    assert "MINIMAX_API_KEY" in (result.error or "")


@pytest.mark.asyncio
async def test_generate_empty_forbidden_list_falls_back_to_presidio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S13 interplay: a session with zero swap replacements must still get
    the Presidio backstop on the outbound media prompt."""
    monkeypatch.setattr(minimax_media, "_api_key", lambda: "must-never-be-read")
    session = store.create("t.pdf", b"%PDF-1.4 junk")  # no replacements
    with pytest.raises(TrustBoundaryViolation):
        await minimax_media.generate_image(
            session.document_id, "Summarise the claim by John Smith.",
        )
