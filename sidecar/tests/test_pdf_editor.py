"""Unit tests for pdf_editor — owns burn-in + page ops on session PDFs.

Each test stands alone: it builds the session state it needs in-process
and asserts on the returned Artifact plus the bytes round-tripped through
canvas_store. No cross-test fixtures, no module-level fakes.
"""

from __future__ import annotations

import pytest


def test_module_importable():
    from app.services import pdf_editor  # noqa: F401


from dataclasses import dataclass, field


@dataclass
class _FakeReplacement:
    placeholder: str = "{{PERSON_1}}"
    entity_type: str = "PERSON"
    original: str = "John Doe"
    confidence: float = 0.99
    source: str = "rule"
    policy: str = "swap"


@dataclass
class _FakeSession:
    document_id: str
    pdf_bytes: bytes
    replacements: list = field(default_factory=list)
    ocr_lines: list = field(default_factory=list)
    source_format: str = "pdf"


def _tiny_pdf(text: str = "Hello John Doe") -> bytes:
    """Return a single-page PDF containing ``text`` as a real text layer."""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    out = doc.tobytes()
    doc.close()
    return out


def test_load_source_reads_session_original(monkeypatch):
    from app.services import pdf_editor
    bytes_in = _tiny_pdf()
    session = _FakeSession(document_id="doc-a", pdf_bytes=bytes_in)
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    got = pdf_editor._load_source("doc-a", "original")

    assert got == bytes_in


def test_load_source_reads_canvas_artifact(monkeypatch, tmp_path):
    from app.services import canvas_store, pdf_editor
    bytes_in = _tiny_pdf("from canvas")
    canvas_store.write("doc-b", "earlier.pdf", bytes_in)
    monkeypatch.setattr(
        pdf_editor, "_get_session",
        lambda doc_id: _FakeSession(document_id=doc_id, pdf_bytes=b""),
    )

    got = pdf_editor._load_source("doc-b", "earlier.pdf")

    assert got == bytes_in


def test_load_source_raises_when_session_missing(monkeypatch):
    from app.services import pdf_editor
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: None)

    with pytest.raises(pdf_editor.ToolExecutionError, match="no session"):
        pdf_editor._load_source("ghost", "original")


def test_load_source_raises_when_original_missing(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(document_id="doc-c", pdf_bytes=b"")
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="no original PDF"):
        pdf_editor._load_source("doc-c", "original")


def test_load_source_raises_when_canvas_artifact_missing(monkeypatch):
    from app.services import pdf_editor
    monkeypatch.setattr(
        pdf_editor, "_get_session",
        lambda doc_id: _FakeSession(document_id=doc_id, pdf_bytes=b""),
    )

    with pytest.raises(pdf_editor.ToolExecutionError, match="not found in Canvas"):
        pdf_editor._load_source("doc-d", "nope.pdf")


def test_find_pii_rects_returns_search_hits():
    from app.services import pdf_editor
    pdf_bytes = _tiny_pdf("Hello John Doe and Jane Roe")
    reps = [
        _FakeReplacement(placeholder="{{PERSON_1}}", original="John Doe"),
        _FakeReplacement(placeholder="{{PERSON_2}}", original="Jane Roe"),
    ]

    rects = pdf_editor._find_pii_rects(pdf_bytes, reps, ocr_lines=[], scope="all")

    assert len(rects) == 2
    assert {r.placeholder for r in rects} == {"{{PERSON_1}}", "{{PERSON_2}}"}
    for r in rects:
        assert r.page == 1
        assert r.x1 > r.x0 and r.y1 > r.y0


def test_find_pii_rects_scope_marked_only_filters_source():
    from app.services import pdf_editor
    pdf_bytes = _tiny_pdf("Hello John Doe and Jane Roe")
    reps = [
        _FakeReplacement(placeholder="{{P_1}}", original="John Doe", source="rule"),
        _FakeReplacement(placeholder="{{P_2}}", original="Jane Roe", source="manual"),
    ]

    rects = pdf_editor._find_pii_rects(
        pdf_bytes, reps, ocr_lines=[], scope="marked_only",
    )

    assert [r.placeholder for r in rects] == ["{{P_2}}"]


def test_find_pii_rects_scope_detected_only_excludes_manual():
    from app.services import pdf_editor
    pdf_bytes = _tiny_pdf("Hello John Doe and Jane Roe")
    reps = [
        _FakeReplacement(placeholder="{{P_1}}", original="John Doe", source="rule"),
        _FakeReplacement(placeholder="{{P_2}}", original="Jane Roe", source="manual"),
    ]

    rects = pdf_editor._find_pii_rects(
        pdf_bytes, reps, ocr_lines=[], scope="detected_only",
    )

    assert [r.placeholder for r in rects] == ["{{P_1}}"]


def test_find_pii_rects_skips_non_swap_policy():
    from app.services import pdf_editor
    pdf_bytes = _tiny_pdf("John Doe")
    reps = [_FakeReplacement(policy="keep", original="John Doe")]

    rects = pdf_editor._find_pii_rects(pdf_bytes, reps, ocr_lines=[], scope="all")

    assert rects == []


def test_find_pii_rects_ocr_fallback_when_text_layer_empty():
    """Scanned PDFs have no text layer; search_for returns nothing and we
    fall back to session.ocr_lines."""
    import pymupdf
    from app.services import pdf_editor

    doc = pymupdf.open()
    doc.new_page()
    pdf_bytes = doc.tobytes()
    doc.close()

    @dataclass
    class _FakeOcrLine:
        page: int = 1
        x0: float = 50
        y0: float = 60
        x1: float = 200
        y1: float = 80
        text: str = "John Doe lives here"

    reps = [_FakeReplacement(placeholder="{{P_1}}", original="John Doe")]
    rects = pdf_editor._find_pii_rects(
        pdf_bytes, reps, ocr_lines=[_FakeOcrLine()], scope="all",
    )

    assert len(rects) == 1
    assert rects[0].page == 1
    assert rects[0].x0 == 50 and rects[0].x1 == 200


def test_verify_boundary_passes_when_no_forbidden_values_present():
    from app.services import pdf_editor
    clean = _tiny_pdf("nothing sensitive here")

    pdf_editor._verify_boundary(
        clean, forbidden_values=["John Doe"], document_id="doc-x",
    )


def test_verify_boundary_raises_when_forbidden_value_survives():
    from app.services import pdf_editor
    leaky = _tiny_pdf("Secret: John Doe SSN 123-45-6789")

    with pytest.raises(pdf_editor.ToolExecutionError, match="verification failed"):
        pdf_editor._verify_boundary(
            leaky, forbidden_values=["John Doe"], document_id="doc-x",
        )


def test_verify_boundary_is_noop_when_forbidden_values_none():
    from app.services import pdf_editor
    any_bytes = _tiny_pdf("John Doe")
    pdf_editor._verify_boundary(
        any_bytes, forbidden_values=None, document_id="doc-x",
    )


def test_burn_in_strips_text_layer(monkeypatch):
    """After burn_in, pdf_extract must NOT recover forbidden values."""
    from app.services import canvas_store, pdf_editor, pdf_extract

    pdf_bytes = _tiny_pdf("SSN 123-45-6789 for John Doe")
    session = _FakeSession(
        document_id="doc-burn",
        pdf_bytes=pdf_bytes,
        replacements=[
            _FakeReplacement(placeholder="{{SSN_1}}", original="123-45-6789"),
            _FakeReplacement(placeholder="{{PERSON_1}}", original="John Doe"),
        ],
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    artifact = pdf_editor.burn_in(
        document_id="doc-burn", filename="redacted.pdf",
        forbidden_values=["123-45-6789", "John Doe"],
    )

    assert artifact.filename == "redacted.pdf"
    assert artifact.mime_type == "application/pdf"
    burnt = canvas_store.read("doc-burn", "redacted.pdf")
    segments, _ = pdf_extract.extract(burnt)
    text = " ".join(s.text for s in segments)
    assert "123-45-6789" not in text
    assert "John Doe" not in text


def test_burn_in_writes_empty_redactions_noop(monkeypatch):
    """When nothing matches the scope, burn_in still writes a copy."""
    from app.services import pdf_editor
    pdf_bytes = _tiny_pdf("nothing interesting here")
    session = _FakeSession(document_id="doc-empty", pdf_bytes=pdf_bytes, replacements=[])
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    artifact = pdf_editor.burn_in(
        document_id="doc-empty", filename="redacted.pdf",
        forbidden_values=[],
    )

    assert artifact.filename == "redacted.pdf"


def test_burn_in_fails_closed_when_verification_fails(monkeypatch):
    """If the redaction step misses a forbidden value (simulated by
    neutralising _find_pii_rects), burn_in must refuse to write."""
    from app.services import canvas_store, pdf_editor
    pdf_bytes = _tiny_pdf("John Doe")
    session = _FakeSession(
        document_id="doc-closed",
        pdf_bytes=pdf_bytes,
        replacements=[_FakeReplacement(original="John Doe")],
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)
    # Simulate a rect-finding miss: no rects → no redactions → text survives.
    monkeypatch.setattr(
        pdf_editor, "_find_pii_rects",
        lambda *a, **k: [],
    )

    written: list = []
    orig_write = canvas_store.write
    monkeypatch.setattr(
        canvas_store, "write",
        lambda doc_id, name, blob: written.append((name, blob)) or orig_write(doc_id, name, blob),
    )

    with pytest.raises(pdf_editor.ToolExecutionError, match="verification failed"):
        pdf_editor.burn_in(
            document_id="doc-closed", filename="bad.pdf",
            forbidden_values=["John Doe"],
        )
    assert written == [], "canvas_store.write must NOT be called on verification failure"


def test_burn_in_verify_failure_does_not_leak_forbidden_value(monkeypatch):
    """Trust-boundary invariant: when verification fails, the raised
    ToolExecutionError message MUST NOT contain the raw forbidden value.
    That string would otherwise propagate via routes/ask.py into the
    next-turn tool-result payload sent to the remote LLM."""
    import pymupdf

    from app.services import pdf_editor

    pdf_bytes = _tiny_pdf("SUPERSECRET123 lives on page 1")
    session = _FakeSession(
        document_id="doc-leak",
        pdf_bytes=pdf_bytes,
        replacements=[_FakeReplacement(original="SUPERSECRET123")],
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)
    # Neutralise the redaction step so the verify gate actually fires
    # on output bytes that still contain the forbidden value. Patch both
    # add_redact_annot (pymupdf munges glyphs on annot creation) and
    # apply_redactions to ensure the text survives into the output.
    monkeypatch.setattr(pymupdf.Page, "add_redact_annot", lambda self, *a, **kw: None)
    monkeypatch.setattr(pymupdf.Page, "apply_redactions", lambda self, *a, **kw: None)

    with pytest.raises(pdf_editor.ToolExecutionError) as excinfo:
        pdf_editor.burn_in(
            document_id="doc-leak", filename="bad.pdf",
            forbidden_values=["SUPERSECRET123"],
        )

    assert "SUPERSECRET123" not in str(excinfo.value)


def test_burn_in_accepts_canvas_source(monkeypatch):
    """Chaining: burn in on a prior Canvas artifact, not the session original."""
    from app.services import canvas_store, pdf_editor
    session = _FakeSession(
        document_id="doc-chain",
        pdf_bytes=b"",
        replacements=[_FakeReplacement(original="Jane Roe")],
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)
    canvas_store.write("doc-chain", "prev.pdf", _tiny_pdf("Jane Roe was here"))

    artifact = pdf_editor.burn_in(
        document_id="doc-chain", filename="final.pdf",
        source="prev.pdf", forbidden_values=["Jane Roe"],
    )

    assert artifact.filename == "final.pdf"


def _multi_page_pdf(labels: list[str]) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    for label in labels:
        page = doc.new_page()
        page.insert_text((72, 72), label)
    out = doc.tobytes()
    doc.close()
    return out


def _labels_of(pdf_bytes: bytes) -> list[str]:
    import pymupdf
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return [page.get_text().strip() for page in doc]
    finally:
        doc.close()


def test_reorder_deletions_only(monkeypatch):
    from app.services import canvas_store, pdf_editor
    session = _FakeSession(
        document_id="doc-r1",
        pdf_bytes=_multi_page_pdf(["A", "B", "C", "D"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    pdf_editor.reorder(
        document_id="doc-r1", filename="out.pdf",
        deletions=[2, 4],
    )

    out = canvas_store.read("doc-r1", "out.pdf")
    assert _labels_of(out) == ["A", "C"]


def test_reorder_rejects_deletion_out_of_range(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(
        document_id="doc-r2",
        pdf_bytes=_multi_page_pdf(["A", "B"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="out of range"):
        pdf_editor.reorder(
            document_id="doc-r2", filename="x.pdf",
            deletions=[5],
        )


def test_reorder_rejects_deletion_duplicate(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(
        document_id="doc-r3",
        pdf_bytes=_multi_page_pdf(["A", "B", "C"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="duplicate"):
        pdf_editor.reorder(
            document_id="doc-r3", filename="x.pdf",
            deletions=[2, 2],
        )


def test_reorder_page_order_permutes_survivors(monkeypatch):
    from app.services import canvas_store, pdf_editor
    session = _FakeSession(
        document_id="doc-r4",
        pdf_bytes=_multi_page_pdf(["A", "B", "C", "D"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    pdf_editor.reorder(
        document_id="doc-r4", filename="out.pdf",
        page_order=[3, 1, 4, 2],
    )

    assert _labels_of(canvas_store.read("doc-r4", "out.pdf")) == ["C", "A", "D", "B"]


def test_reorder_page_order_indexes_post_deletion(monkeypatch):
    from app.services import canvas_store, pdf_editor
    session = _FakeSession(
        document_id="doc-r5",
        pdf_bytes=_multi_page_pdf(["A", "B", "C", "D", "E"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    # Delete B (2) and D (4); survivors are [A, C, E].
    # Reorder survivors as [E, A, C] → page_order over post-deletion = [3, 1, 2].
    pdf_editor.reorder(
        document_id="doc-r5", filename="out.pdf",
        deletions=[2, 4], page_order=[3, 1, 2],
    )

    assert _labels_of(canvas_store.read("doc-r5", "out.pdf")) == ["E", "A", "C"]


def test_reorder_rejects_page_order_wrong_length(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(
        document_id="doc-r6",
        pdf_bytes=_multi_page_pdf(["A", "B", "C"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="must list every surviving page"):
        pdf_editor.reorder(
            document_id="doc-r6", filename="x.pdf",
            page_order=[1, 2],
        )


def test_reorder_rejects_page_order_duplicate(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(
        document_id="doc-r7",
        pdf_bytes=_multi_page_pdf(["A", "B", "C"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="duplicate"):
        pdf_editor.reorder(
            document_id="doc-r7", filename="x.pdf",
            page_order=[1, 2, 2],
        )


def _rotations_of(pdf_bytes: bytes) -> list[int]:
    import pymupdf
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return [page.rotation for page in doc]
    finally:
        doc.close()


def test_reorder_rotations_applied_to_final_positions(monkeypatch):
    from app.services import canvas_store, pdf_editor
    session = _FakeSession(
        document_id="doc-r8",
        pdf_bytes=_multi_page_pdf(["A", "B", "C"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    # After page_order=[3,1,2] the sequence is [C, A, B].
    # Rotate final page 1 (C) by 90, final page 3 (B) by 180.
    pdf_editor.reorder(
        document_id="doc-r8", filename="out.pdf",
        page_order=[3, 1, 2],
        rotations={1: 90, 3: 180},
    )

    out = canvas_store.read("doc-r8", "out.pdf")
    assert _rotations_of(out) == [90, 0, 180]


def test_reorder_rejects_invalid_rotation_angle(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(
        document_id="doc-r9",
        pdf_bytes=_multi_page_pdf(["A", "B"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="must be 90, 180, or 270"):
        pdf_editor.reorder(
            document_id="doc-r9", filename="x.pdf",
            rotations={1: 45},
        )


def test_reorder_rejects_rotation_out_of_range(monkeypatch):
    from app.services import pdf_editor
    session = _FakeSession(
        document_id="doc-r10",
        pdf_bytes=_multi_page_pdf(["A", "B"]),
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    with pytest.raises(pdf_editor.ToolExecutionError, match="out of range"):
        pdf_editor.reorder(
            document_id="doc-r10", filename="x.pdf",
            rotations={99: 90},
        )


def test_scope_filter_allows_rect_only_replacement():
    from app.services import pdf_editor
    from app.session import RectMark
    r = _FakeReplacement(
        placeholder="{{CUSTOM_1}}", entity_type="custom",
        original="", source="manual", policy="swap",
    )
    # Tack rects on — _FakeReplacement doesn't declare the field,
    # so attach it as an attribute (getattr in _scope_filter).
    object.__setattr__(r, "rects", [RectMark(page=1, x0=0, y0=0, x1=10, y1=10)])

    assert pdf_editor._scope_filter(r, "all") is True


def test_scope_filter_rejects_empty_original_without_rects():
    from app.services import pdf_editor
    r = _FakeReplacement(original="", policy="swap")
    assert pdf_editor._scope_filter(r, "all") is False


def test_scope_filter_rejects_retain_policy_even_with_rects():
    from app.services import pdf_editor
    from app.session import RectMark
    r = _FakeReplacement(policy="retain", original="")
    object.__setattr__(r, "rects", [RectMark(page=1, x0=0, y0=0, x1=10, y1=10)])
    assert pdf_editor._scope_filter(r, "all") is False


def test_find_pii_rects_honours_replacement_rects(monkeypatch):
    from app.services import pdf_editor
    from app.session import RectMark

    r = _FakeReplacement(
        placeholder="{{CUSTOM_1}}", entity_type="custom",
        original="", source="manual", policy="swap",
    )
    object.__setattr__(r, "rects", [
        RectMark(page=1, x0=100, y0=200, x1=300, y1=240),
    ])
    pdf_bytes = _tiny_pdf("unrelated text")

    out = pdf_editor._find_pii_rects(pdf_bytes, [r], ocr_lines=[], scope="all")

    assert len(out) == 1
    assert out[0].page == 1
    assert (out[0].x0, out[0].y0, out[0].x1, out[0].y1) == (100, 200, 300, 240)
    assert out[0].placeholder == "{{CUSTOM_1}}"
    assert out[0].original == ""


def test_find_pii_rects_mixes_text_and_rect_replacements():
    from app.services import pdf_editor
    from app.session import RectMark

    text_r = _FakeReplacement(
        placeholder="{{PERSON_1}}", original="John Doe",
        source="rule", policy="swap",
    )
    rect_r = _FakeReplacement(
        placeholder="{{CUSTOM_1}}", entity_type="custom",
        original="", source="manual", policy="swap",
    )
    object.__setattr__(rect_r, "rects", [
        RectMark(page=1, x0=10, y0=10, x1=50, y1=20),
    ])
    pdf_bytes = _tiny_pdf("Hello John Doe")

    out = pdf_editor._find_pii_rects(
        pdf_bytes, [text_r, rect_r], ocr_lines=[], scope="all",
    )

    placeholders = {r.placeholder for r in out}
    assert "{{PERSON_1}}" in placeholders  # text-layer hit
    assert "{{CUSTOM_1}}" in placeholders  # rect branch


def test_burn_in_rect_only_replacement_clears_region(monkeypatch, tmp_path):
    """End-to-end: a rect over real text → burnt PDF has empty rect."""
    from app.services import canvas_store, pdf_editor
    from app.session import RectMark
    import pymupdf

    # Build a PDF where "SECRET" sits at a known location.
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((100, 150), "SECRET")
    pdf_bytes = doc.tobytes()
    doc.close()

    # Rect covering (approx) the "SECRET" glyphs.
    r = _FakeReplacement(
        placeholder="{{CUSTOM_1}}", entity_type="custom",
        original="", source="manual", policy="swap",
    )
    object.__setattr__(r, "rects", [
        RectMark(page=1, x0=95, y0=140, x1=200, y1=165),
    ])
    session = _FakeSession(
        document_id="doc-burn",
        pdf_bytes=pdf_bytes,
        replacements=[r],
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    artifact = pdf_editor.burn_in(
        document_id="doc-burn", filename="out.pdf",
    )

    burnt = canvas_store.read("doc-burn", artifact.filename)
    verify = pymupdf.open(stream=burnt, filetype="pdf")
    try:
        residual = verify[0].get_textbox(pymupdf.Rect(95, 140, 200, 165))
        assert residual.strip() == "", f"SECRET still readable: {residual!r}"
    finally:
        verify.close()


def test_burn_in_region_verify_fails_closed(monkeypatch):
    """If apply_redactions is mocked out, the region-extract post-condition
    must catch the unredacted text and raise ToolExecutionError."""
    from app.services import pdf_editor
    from app.session import RectMark
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((100, 150), "LEAK")
    pdf_bytes = doc.tobytes()
    doc.close()

    r = _FakeReplacement(
        placeholder="{{CUSTOM_1}}", entity_type="custom",
        original="", source="manual", policy="swap",
    )
    object.__setattr__(r, "rects", [
        RectMark(page=1, x0=95, y0=140, x1=200, y1=165),
    ])
    session = _FakeSession(
        document_id="doc-fail", pdf_bytes=pdf_bytes, replacements=[r],
    )
    monkeypatch.setattr(pdf_editor, "_get_session", lambda doc_id: session)

    # Neuter apply_redactions: the rect annot is added but never applied,
    # so the text survives → post-condition must fire.
    monkeypatch.setattr(pymupdf.Page, "apply_redactions", lambda self, *a, **k: None)

    with pytest.raises(pdf_editor.ToolExecutionError, match="post-redaction verify failed"):
        pdf_editor.burn_in(document_id="doc-fail", filename="out.pdf")
