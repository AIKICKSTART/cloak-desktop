"""Unit tests for the Phase 3 agent_tools entries: burn_in_redactions
and reorder_pages. Kept separate from test_doc_authoring.py so the new
PDF-editing surface has its own regression home."""

from __future__ import annotations

import pytest


def test_burn_in_redactions_routes_to_pdf_editor(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, pdf_editor

    called: dict = {}

    def fake_burn_in(**kwargs):
        called.update(kwargs)
        return canvas_store.Artifact(
            filename=kwargs["filename"], mime_type="application/pdf",
            size=42, created_at=time.time(),
        )

    monkeypatch.setattr(pdf_editor, "burn_in", fake_burn_in)

    result = agent_tools.run_tool(
        name="burn_in_redactions",
        arguments={"filename": "red.pdf", "source": "original", "scope": "all"},
        document_id="doc-e1",
        forbidden_values=["x"],
    )

    assert result.tool_name == "burn_in_redactions"
    assert result.filename == "red.pdf"
    assert called == {
        "document_id": "doc-e1",
        "filename": "red.pdf",
        "source": "original",
        "scope": "all",
        "forbidden_values": ["x"],
    }


def test_burn_in_redactions_auto_appends_pdf_extension(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, pdf_editor
    monkeypatch.setattr(
        pdf_editor, "burn_in",
        lambda **kw: canvas_store.Artifact(
            filename=kw["filename"], mime_type="application/pdf",
            size=1, created_at=time.time(),
        ),
    )

    result = agent_tools.run_tool(
        name="burn_in_redactions",
        arguments={"filename": "brief"},  # missing .pdf
        document_id="doc-e2", forbidden_values=[],
    )
    assert result.filename == "brief.pdf"


def test_burn_in_redactions_defaults_scope_to_all(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, pdf_editor
    captured: dict = {}
    monkeypatch.setattr(
        pdf_editor, "burn_in",
        lambda **kw: captured.update(kw) or canvas_store.Artifact(
            filename=kw["filename"], mime_type="application/pdf",
            size=1, created_at=time.time(),
        ),
    )

    agent_tools.run_tool(
        name="burn_in_redactions",
        arguments={"filename": "x.pdf"},
        document_id="doc-e3", forbidden_values=[],
    )
    assert captured["scope"] == "all"
    assert captured["source"] == "original"


def test_reorder_pages_routes_to_pdf_editor(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, pdf_editor
    captured: dict = {}
    monkeypatch.setattr(
        pdf_editor, "reorder",
        lambda **kw: captured.update(kw) or canvas_store.Artifact(
            filename=kw["filename"], mime_type="application/pdf",
            size=9, created_at=time.time(),
        ),
    )

    result = agent_tools.run_tool(
        name="reorder_pages",
        arguments={
            "filename": "final.pdf",
            "source": "redacted.pdf",
            "deletions": [2],
            "page_order": [3, 1],
            "rotations": {"1": 90},
        },
        document_id="doc-r", forbidden_values=[],
    )

    assert result.filename == "final.pdf"
    assert captured["source"] == "redacted.pdf"
    assert captured["deletions"] == [2]
    assert captured["page_order"] == [3, 1]
    # Rotation keys arrive as strings over JSON — the dispatcher normalises.
    assert captured["rotations"] == {1: 90}


def test_reorder_pages_rejects_non_integer_rotation_keys(monkeypatch):
    from app.services import agent_tools, pdf_editor
    monkeypatch.setattr(pdf_editor, "reorder", lambda **kw: None)

    with pytest.raises(agent_tools.ToolExecutionError, match="rotations keys"):
        agent_tools.run_tool(
            name="reorder_pages",
            arguments={"filename": "x.pdf", "rotations": {"a": 90}},
            document_id="doc-r", forbidden_values=[],
        )


def test_reorder_pages_filename_must_end_pdf():
    from app.services import agent_tools
    with pytest.raises(agent_tools.ToolExecutionError, match="only"):
        agent_tools.run_tool(
            name="reorder_pages",
            arguments={"filename": "bad name with spaces"},
            document_id="doc-r", forbidden_values=[],
        )


def test_document_studio_tools_route_to_local_builder(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, document_studio

    captured: list[tuple[str, str]] = []

    def fake_run_action(document_id, action):
        captured.append((document_id, action))
        return canvas_store.Artifact(
            filename=f"{action}.md",
            mime_type="text/markdown",
            size=11,
            created_at=time.time(),
        )

    monkeypatch.setattr(document_studio, "run_action", fake_run_action)

    result = agent_tools.run_tool(
        name="write_report_email_canvas",
        arguments={},
        document_id="doc-studio",
        forbidden_values=["raw"],
    )

    assert captured == [("doc-studio", "data-email")]
    assert result.tool_name == "write_report_email_canvas"
    assert result.filename == "data-email.md"


def test_document_studio_outputs_do_not_replace_synthesized_preview(tmp_path, monkeypatch):
    from app.services import canvas_store, doc_authoring, document_studio
    from app.session import store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)
    source_blob = doc_authoring.sheets_to_xlsx_bytes([
        {
            "name": "Source",
            "rows": [
                ["Name", "Amount"],
                ["{{PERSON_1}}", "125000"],
                ["Total", "=B2"],
            ],
        }
    ])
    session = store.create("source.xlsx", source_blob, source_format="xlsx")
    session.transformed_text = "{{PERSON_1}} 125000"
    session.synthesized_text = "Avery Stone 125000"
    session.placeholder_to_synthetic = {"{{PERSON_1}}": "Avery Stone"}
    session.rendered_variants["synthesized"] = b"source-aligned-preview"

    artifact = document_studio.build_excel_model(session)

    assert artifact.filename == "cloak_excel_formula_studio.xlsx"
    assert session.rendered_variants["synthesized"] == b"source-aligned-preview"


def test_agent_can_edit_synthesized_xlsx_preview(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, preview_editor

    captured: dict = {}

    def fake_set_xlsx_cell(document_id, **kwargs):
        captured.update({"document_id": document_id, **kwargs})
        return canvas_store.Artifact(
            filename=kwargs["filename"],
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size=12,
            created_at=time.time(),
        )

    monkeypatch.setattr(preview_editor, "set_xlsx_cell", fake_set_xlsx_cell)

    result = agent_tools.run_tool(
        name="set_xlsx_cell_canvas",
        arguments={
            "sheet_name": "Offer model",
            "cell": "B10",
            "value": "=SUM(B2:B9)",
            "filename": "agent.xlsx",
        },
        document_id="doc-agent-xlsx",
        forbidden_values=[],
    )

    assert result.tool_name == "set_xlsx_cell_canvas"
    assert captured["document_id"] == "doc-agent-xlsx"
    assert captured["sheet_name"] == "Offer model"
    assert captured["cell"] == "B10"
    assert captured["value"] == "=SUM(B2:B9)"


def test_agent_can_append_docx_section(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, preview_editor

    captured: dict = {}

    def fake_append_docx_section(document_id, **kwargs):
        captured.update({"document_id": document_id, **kwargs})
        return canvas_store.Artifact(
            filename=kwargs["filename"],
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            size=12,
            created_at=time.time(),
        )

    monkeypatch.setattr(preview_editor, "append_docx_section", fake_append_docx_section)

    result = agent_tools.run_tool(
        name="append_docx_section_canvas",
        arguments={"heading": "Agent Findings", "bullets": ["Review gates"]},
        document_id="doc-agent-docx",
        forbidden_values=[],
    )

    assert result.tool_name == "append_docx_section_canvas"
    assert captured["heading"] == "Agent Findings"
    assert captured["bullets"] == ["Review gates"]


def test_agent_can_apply_xlsx_analysis_pack(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, preview_editor

    captured: dict = {}

    def fake_apply_xlsx_analysis_pack(document_id, **kwargs):
        captured.update({"document_id": document_id, **kwargs})
        return canvas_store.Artifact(
            filename=kwargs["filename"],
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size=20,
            created_at=time.time(),
        )

    monkeypatch.setattr(preview_editor, "apply_xlsx_analysis_pack", fake_apply_xlsx_analysis_pack)

    result = agent_tools.run_tool(
        name="apply_xlsx_analysis_pack_canvas",
        arguments={"sheet_name": "Monthly forecast", "filename": "analysis.xlsx"},
        document_id="doc-agent-analysis",
        forbidden_values=[],
    )

    assert result.tool_name == "apply_xlsx_analysis_pack_canvas"
    assert captured["document_id"] == "doc-agent-analysis"
    assert captured["sheet_name"] == "Monthly forecast"


def test_agent_can_append_docx_review_pack(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, preview_editor

    captured: dict = {}

    def fake_append_docx_review_pack(document_id, **kwargs):
        captured.update({"document_id": document_id, **kwargs})
        return canvas_store.Artifact(
            filename=kwargs["filename"],
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            size=22,
            created_at=time.time(),
        )

    monkeypatch.setattr(preview_editor, "append_docx_review_pack", fake_append_docx_review_pack)

    result = agent_tools.run_tool(
        name="append_docx_review_pack_canvas",
        arguments={"title": "Protected Review"},
        document_id="doc-agent-review",
        forbidden_values=[],
    )

    assert result.tool_name == "append_docx_review_pack_canvas"
    assert captured["title"] == "Protected Review"


def test_agent_can_stamp_pdf_preview(monkeypatch):
    import time

    from app.services import agent_tools, canvas_store, preview_editor

    captured: dict = {}

    def fake_save_pdf_edit(document_id, **kwargs):
        captured.update({"document_id": document_id, **kwargs})
        return canvas_store.Artifact(
            filename=kwargs["filename"],
            mime_type="application/pdf",
            size=24,
            created_at=time.time(),
        )

    monkeypatch.setattr(preview_editor, "save_pdf_edit", fake_save_pdf_edit)

    result = agent_tools.run_tool(
        name="stamp_pdf_preview_canvas",
        arguments={"kind": "redaction", "note": "Protected redaction review"},
        document_id="doc-agent-pdf",
        forbidden_values=[],
    )

    assert result.tool_name == "stamp_pdf_preview_canvas"
    assert captured["kind"] == "redaction"
    assert captured["note"] == "Protected redaction review"


def test_tools_schema_is_json_serialisable():
    import json

    from app.services.agent_tools import TOOLS

    raw = json.dumps(TOOLS)
    assert '"burn_in_redactions"' in raw
    assert '"reorder_pages"' in raw
    assert '"write_report_email_canvas"' in raw
    assert '"set_xlsx_cell_canvas"' in raw
    assert '"apply_xlsx_analysis_pack_canvas"' in raw
    assert '"append_docx_section_canvas"' in raw
    assert '"append_docx_review_pack_canvas"' in raw
    assert '"stamp_pdf_preview_canvas"' in raw
