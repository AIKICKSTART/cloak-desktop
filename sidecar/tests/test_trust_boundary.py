"""THE load-bearing test of the entire product claim.

If this test fails, we have no product. It asserts, under realistic end-to-end
conditions (real PDF extract + real Presidio detection + real replacer + real
restorer), that the LLM never sees a single byte of any known PII value.

Runs on every commit. Failure = CI block.
"""

from __future__ import annotations

import importlib
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient


def test_single_llm_import_site() -> None:
    """Structural check: only ``app.services.llm_client`` may import ``openai``."""
    app_root = Path(__file__).resolve().parent.parent / "app"
    offenders: list[str] = []
    for py in app_root.rglob("*.py"):
        rel = py.relative_to(app_root)
        if str(rel).replace("\\", "/") == "services/llm_client.py":
            continue
        text = py.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import openai", "from openai")):
                offenders.append(f"{rel}: {stripped}")
    assert not offenders, f"Only llm_client.py may import openai. Offenders: {offenders}"


@pytest.mark.asyncio
async def test_full_pipeline_leaks_no_pii_to_the_llm(
    claim_form_pdf: bytes, pii, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    """
    Given a PDF containing every PII value in :class:`PiiFixture`,
    when we walk upload → extract → replace → ask,
    then the captured LLM prompt contains zero raw PII values.
    """
    from app.config import settings
    from app.main import app
    from app.services import llm_client as llm

    captured: list[str] = []
    monkeypatch.setattr(settings, "trusted_demo_token", "demo-token")

    class CapturingClient:
        async def stream_with_tools(
            self,
            messages,
            *,
            model=None,
            tools=None,
            forbidden_values=None,
        ) -> AsyncIterator[object]:
            user_prompt = next(m["content"] for m in messages if m["role"] == "user")
            captured.append(user_prompt)
            yield llm.TextDelta(content="{{PERSON_1}} summary.")
            yield llm.StreamStop(finish_reason="stop")

    monkeypatch.setattr(llm, "chat_client", CapturingClient())

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            data={"demo_slug": "acrobat"},
            files={"file": ("c.pdf", claim_form_pdf, "application/pdf")},
            headers={"x-cloak-demo-token": "demo-token"},
        )
        doc = r.json()["documentId"]
        await client.post("/api/extract", json={"documentId": doc})
        await client.post("/api/replace", json={"documentId": doc})
        async with client.stream(
            "POST",
            "/api/ask",
            json={"documentId": doc, "question": "Who is involved?"},
            timeout=30.0,
        ) as response:
            async for _ in response.aiter_bytes():
                pass

    assert len(captured) == 1, "LLM client was called exactly once"
    outbound = captured[0]
    for value in pii.all_values():
        assert value not in outbound, (
            f"TRUST BOUNDARY VIOLATION: '{value}' reached the LLM payload."
        )


def test_session_store_has_no_disk_persistence() -> None:
    """The session store must be in-memory only. No disk, no redis, no pickle."""
    session_module = importlib.import_module("app.session")
    text = Path(session_module.__file__).read_text(encoding="utf-8")
    forbidden = ["pickle", "redis", "sqlite", "open(", "shelve", "aiofiles"]
    for needle in forbidden:
        assert needle not in text, f"app/session.py must not use {needle!r}"
