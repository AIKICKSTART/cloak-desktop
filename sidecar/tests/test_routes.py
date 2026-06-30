"""End-to-end HTTP tests for the FastAPI app (LLM mocked)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_upload_extract_replace_ledger_flow(claim_form_pdf: bytes, pii) -> None:  # type: ignore[no-untyped-def]
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Upload
        r = await client.post(
            "/api/upload",
            files={"file": ("claim-form.pdf", claim_form_pdf, "application/pdf")},
        )
        assert r.status_code == 200
        upload = r.json()
        document_id = upload["documentId"]
        assert upload["status"] == "uploaded"

        # 2. Extract
        r = await client.post("/api/extract", json={"documentId": document_id})
        assert r.status_code == 200
        assert r.json()["status"] == "extracted"
        segments = r.json()["segments"]
        assert len(segments) > 0

        # 3. Replace
        r = await client.post("/api/replace", json={"documentId": document_id})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "replaced"
        transformed = body["transformedText"]
        for value in pii.all_values():
            assert value not in transformed, f"leaked via HTTP: {value}"
        assert len(body["replacements"]) >= 4  # at least person, address, email, phone, account

        # 4. Ledger
        r = await client.get(f"/api/ledger/{document_id}")
        assert r.status_code == 200
        items = r.json()["items"]
        assert all("placeholder" in i and "entityType" in i for i in items)


@pytest.mark.asyncio
async def test_extract_unknown_document_returns_404() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/api/extract", json={"documentId": "doc_missing"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_upload_rejects_non_pdf() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            files={"file": ("hello.txt", b"hello", "text/plain")},
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_upload_rejects_empty_body() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            files={"file": ("empty.pdf", b"", "application/pdf")},
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_upload_from_desktop_preview_origin_allows_local_chat(
    claim_form_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import settings
    from app.session import store

    monkeypatch.setattr(settings, "local_api_token", None)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/upload",
            files={"file": ("claim-form.pdf", claim_form_pdf, "application/pdf")},
            headers={"Origin": "http://127.0.0.1:4174"},
        )

    assert r.status_code == 200
    session = store.get(r.json()["documentId"])
    assert session is not None
    assert session.chat_allowed is True


@pytest.mark.asyncio
async def test_ask_streams_restored_answer_when_llm_is_mocked(
    claim_form_pdf: bytes, pii, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    """The full golden path with a faked LLM that echoes placeholders.

    We assert three things:
      1. The /ask SSE stream emits a restored answer containing the original PII.
      2. The LLM client never saw any raw PII (captured in ``seen_prompts``).
      3. The trust boundary held over the full flow.
    """
    from app.config import settings
    from app.services import llm_client as llm

    seen_prompts: list[str] = []
    monkeypatch.setattr(settings, "trusted_demo_token", "demo-token")

    class FakeClient:
        async def stream_with_tools(
            self,
            messages,
            *,
            model=None,
            tools=None,
            forbidden_values=None,
        ) -> AsyncIterator[object]:
            # Phase 2: ask.py drives the tool-use loop. Echo back text
            # only — no tool calls — so the loop yields one turn and
            # finishes.
            user_prompt = next(m["content"] for m in messages if m["role"] == "user")
            seen_prompts.append(user_prompt)
            for value in pii.all_values():
                assert value not in user_prompt, f"LLM would have received: {value}"
            reply = (
                "The claim was lodged by {{PERSON_1}} residing at {{ADDRESS_1}}, "
                "under account {{ACCOUNT_1}}. Contact: {{EMAIL_1}}, {{PHONE_1}}."
            )
            for i in range(0, len(reply), 7):
                yield llm.TextDelta(content=reply[i : i + 7])
            yield llm.StreamStop(finish_reason="stop")

    monkeypatch.setattr(llm, "chat_client", FakeClient())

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
            json={"documentId": doc, "question": "Summarise the claim."},
            timeout=30.0,
        ) as response:
            assert response.status_code == 200
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk

    text = body.decode("utf-8")

    # The restored answer stream should mention original values (AC-10).
    assert pii.person in text
    assert pii.account in text
    assert pii.email in text
    assert pii.phone in text

    # The LLM saw the transformed text only — no raw PII (NFR-1).
    assert len(seen_prompts) == 1
    for value in pii.all_values():
        assert value not in seen_prompts[0]


@pytest.mark.asyncio
async def test_ask_blocks_non_demo_upload_before_llm_call(
    claim_form_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import llm_client as llm

    called = False

    class FakeClient:
        async def stream_with_tools(self, messages, *, model=None, tools=None, forbidden_values=None):
            nonlocal called
            called = True
            yield llm.TextDelta(content="should not run")

    monkeypatch.setattr(llm, "chat_client", FakeClient())

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _upload_extract_replace(
            client,
            claim_form_pdf,
            chat_allowed=False,
        )
        async with client.stream(
            "POST",
            "/api/ask",
            json={"documentId": doc, "question": "Summarise the claim."},
            timeout=30.0,
        ) as response:
            assert response.status_code == 200
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk

    assert '"code": "CHAT_DEMO_ONLY"' in body.decode("utf-8")
    assert called is False


@pytest.mark.asyncio
async def test_ask_routes_selected_cli_model(
    claim_form_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routes import ask as ask_route
    from app.services import llm_client as llm

    called: dict[str, object] = {}

    class FakeCliChatClient:
        async def stream_with_tools(self, messages, *, model_id, tools, forbidden_values=None):
            called["model_id"] = model_id
            called["tools"] = tools
            called["forbidden_values"] = forbidden_values
            yield llm.TextDelta(content="CLI saw {{PERSON_1}}")
            yield llm.StreamStop(finish_reason="stop")

    monkeypatch.setattr(ask_route, "cli_available", lambda provider: provider == "claude")
    monkeypatch.setattr(ask_route, "CliChatClient", FakeCliChatClient)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _upload_extract_replace(client, claim_form_pdf)
        async with client.stream(
            "POST",
            "/api/ask",
            json={
                "documentId": doc,
                "question": "Summarise the claim.",
                "model": "claude-sonnet",
            },
            timeout=30.0,
        ) as response:
            assert response.status_code == 200
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk

    text = body.decode("utf-8")
    assert '"backend": "cli"' in text
    assert "CLI saw John Smith" in text
    assert called["model_id"] == "claude-sonnet"
    assert called["tools"]


async def _upload_extract_replace(
    client,
    pdf_bytes: bytes,
    *,
    chat_allowed: bool = True,
) -> str:
    """Helper — run the three prep endpoints and return the document_id."""
    r = await client.post(
        "/api/upload",
        files={"file": ("c.pdf", pdf_bytes, "application/pdf")},
    )
    doc = r.json()["documentId"]
    if chat_allowed:
        from app.session import store

        session = store.get(doc)
        assert session is not None
        session.chat_allowed = True
    await client.post("/api/extract", json={"documentId": doc})
    await client.post("/api/replace", json={"documentId": doc})
    return doc


def _make_tool_call_client(tool_name: str, arguments_json: str):
    """Build a FakeClient that emits one tool_call on its first turn and
    a plain text 'done' on its second turn (post tool-result)."""
    from app.services import llm_client as llm

    state = {"turn": 0}

    class FakeToolCallClient:
        async def stream_with_tools(self, messages, *, model=None, tools=None, forbidden_values=None):
            turn = state["turn"]
            state["turn"] += 1
            if turn == 0:
                yield llm.ToolCallDelta(
                    index=0,
                    id="call_1",
                    name=tool_name,
                    arguments=arguments_json,
                )
                yield llm.StreamStop(finish_reason="tool_calls")
            else:
                yield llm.TextDelta(content="done")
                yield llm.StreamStop(finish_reason="stop")

    return FakeToolCallClient()


@pytest.mark.asyncio
async def test_tool_loop_emits_sse_for_burn_in_redactions(
    claim_form_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/ask emits tool_use_started + tool_use_completed when the model
    calls burn_in_redactions."""
    import time

    from app.services import canvas_store, pdf_editor
    from app.services import llm_client as llm

    monkeypatch.setattr(
        pdf_editor,
        "burn_in",
        lambda **kw: canvas_store.Artifact(
            filename=kw["filename"],
            mime_type="application/pdf",
            size=123,
            created_at=time.time(),
        ),
    )
    monkeypatch.setattr(
        llm,
        "chat_client",
        _make_tool_call_client("burn_in_redactions", '{"filename": "redacted.pdf"}'),
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _upload_extract_replace(client, claim_form_pdf)
        async with client.stream(
            "POST",
            "/api/ask",
            json={"documentId": doc, "question": "redact please"},
            timeout=30.0,
        ) as response:
            assert response.status_code == 200
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk

    text = body.decode("utf-8")
    assert '"tool_use_started"' in text
    assert '"name": "burn_in_redactions"' in text
    assert '"tool_use_completed"' in text
    assert '"filename": "redacted.pdf"' in text
    assert '"tool_use_failed"' not in text


@pytest.mark.asyncio
async def test_tool_loop_emits_sse_for_reorder_pages(
    claim_form_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/ask emits tool_use_started + tool_use_completed when the model
    calls reorder_pages."""
    import time

    from app.services import canvas_store, pdf_editor
    from app.services import llm_client as llm

    monkeypatch.setattr(
        pdf_editor,
        "reorder",
        lambda **kw: canvas_store.Artifact(
            filename=kw["filename"],
            mime_type="application/pdf",
            size=321,
            created_at=time.time(),
        ),
    )
    monkeypatch.setattr(
        llm,
        "chat_client",
        _make_tool_call_client(
            "reorder_pages",
            '{"filename": "edited.pdf", "deletions": [1]}',
        ),
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        doc = await _upload_extract_replace(client, claim_form_pdf)
        async with client.stream(
            "POST",
            "/api/ask",
            json={"documentId": doc, "question": "delete page 1"},
            timeout=30.0,
        ) as response:
            assert response.status_code == 200
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk

    text = body.decode("utf-8")
    assert '"tool_use_started"' in text
    assert '"name": "reorder_pages"' in text
    assert '"tool_use_completed"' in text
    assert '"filename": "edited.pdf"' in text
    assert '"tool_use_failed"' not in text


# ---------------------------------------------------------------------------
# POST /api/pii/mark-rect  (Task 8 — Phase 4)
# ---------------------------------------------------------------------------


async def _seed_session(client, claim_form_pdf: bytes) -> str:
    """Upload a PDF and return the document_id without running extract/replace."""
    r = await client.post(
        "/api/upload",
        files={"file": ("x.pdf", claim_form_pdf, "application/pdf")},
    )
    assert r.status_code == 200
    return r.json()["documentId"]


@pytest.mark.asyncio
async def test_mark_rect_creates_replacement_with_rects(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _seed_session(client, claim_form_pdf)

        resp = await client.post(
            "/api/pii/mark-rect",
            json={
                "documentId": document_id,
                "page": 1,
                "x0": 100.0,
                "y0": 200.0,
                "x1": 300.0,
                "y1": 240.0,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["documentId"] == document_id
        assert body["placeholder"].startswith("{{CUSTOM_")
        assert body["totalReplacements"] >= 1

        # Session-level invariants.
        from app.session import store

        session = store.get(document_id)
        matching = [r for r in session.replacements if r.placeholder == body["placeholder"]]
        assert len(matching) == 1
        r = matching[0]
        assert r.original == ""
        assert r.entity_type == "custom"
        assert r.source == "manual"
        assert r.policy == "swap"
        assert r.rects is not None and len(r.rects) == 1
        assert (r.rects[0].x0, r.rects[0].y0, r.rects[0].x1, r.rects[0].y1) == (
            100.0,
            200.0,
            300.0,
            240.0,
        )
        assert session.custom_edits is True


@pytest.mark.asyncio
async def test_mark_rect_rejects_out_of_range_page(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _seed_session(client, claim_form_pdf)

        resp = await client.post(
            "/api/pii/mark-rect",
            json={
                "documentId": document_id,
                "page": 99,
                "x0": 1,
                "y0": 1,
                "x1": 10,
                "y1": 10,
            },
        )
        assert resp.status_code == 400
        assert "page" in resp.json()["detail"]["error"]["message"].lower()


@pytest.mark.asyncio
async def test_mark_rect_rejects_inverted_coords(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _seed_session(client, claim_form_pdf)

        resp = await client.post(
            "/api/pii/mark-rect",
            json={
                "documentId": document_id,
                "page": 1,
                "x0": 100,
                "y0": 100,
                "x1": 50,
                "y1": 50,
            },
        )
        assert resp.status_code == 400


@pytest.mark.asyncio
async def test_mark_rect_rejects_missing_session() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/pii/mark-rect",
            json={
                "documentId": "doc_ghost000000",
                "page": 1,
                "x0": 0,
                "y0": 0,
                "x1": 10,
                "y1": 10,
            },
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# POST /api/pii/unmark-rect  (Task 9 — Phase 4)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unmark_rect_removes_replacement_and_invalidates_variants(
    claim_form_pdf: bytes,
) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _seed_session(client, claim_form_pdf)

        mark_resp = await client.post(
            "/api/pii/mark-rect",
            json={
                "documentId": document_id,
                "page": 1,
                "x0": 10,
                "y0": 10,
                "x1": 100,
                "y1": 30,
            },
        )
        assert mark_resp.status_code == 200
        placeholder = mark_resp.json()["placeholder"]

        from app.session import store

        store.get(document_id).rendered_variants["original"] = b"stale"

        resp = await client.post(
            "/api/pii/unmark-rect",
            json={
                "documentId": document_id,
                "placeholder": placeholder,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["removed"] == 1

        session = store.get(document_id)
        assert all(r.placeholder != placeholder for r in session.replacements)
        assert session.rendered_variants == {}, "variants must be invalidated"


@pytest.mark.asyncio
async def test_unmark_rect_404_when_placeholder_missing(claim_form_pdf: bytes) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _seed_session(client, claim_form_pdf)

        resp = await client.post(
            "/api/pii/unmark-rect",
            json={
                "documentId": document_id,
                "placeholder": "{{CUSTOM_999}}",
            },
        )
        assert resp.status_code == 404
