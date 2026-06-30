"""Phase 2: doc_authoring + agent_tools.

Round-trip the structured tool-call payload through the authoring
service and verify the rendered bytes are valid office documents.
Also verify the trust-boundary gate fires when the model would write
out a forbidden raw value.
"""

from __future__ import annotations

import io

import pytest
from docx import Document
from openpyxl import load_workbook

from app.services import agent_tools, doc_authoring
from app.services.llm_client import TrustBoundaryViolation

# ----- doc_authoring round-trips ----------------------------------------------


def test_markdown_to_bytes_returns_utf8() -> None:
    out = doc_authoring.markdown_to_bytes("# Hello\n\nWorld — and é.")
    assert isinstance(out, bytes)
    assert out.decode("utf-8").startswith("# Hello")


def test_blocks_to_docx_round_trip() -> None:
    blocks = [
        {"type": "heading", "level": 1, "content": "Engagement Brief"},
        {"type": "paragraph", "content": "Summary of the matter."},
        {"type": "list", "items": ["First", "Second"], "ordered": True},
        {"type": "table", "rows": [["Name", "Role"], ["{{PERSON_1}}", "Director"]]},
    ]
    blob = doc_authoring.blocks_to_docx_bytes(blocks)
    doc = Document(io.BytesIO(blob))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Engagement Brief" in text
    assert "Summary of the matter." in text
    # Table cells live outside doc.paragraphs
    table_text = "\n".join(
        cell.text for table in doc.tables for row in table.rows for cell in row.cells
    )
    assert "{{PERSON_1}}" in table_text
    assert "Director" in table_text


def test_sheets_to_xlsx_round_trip() -> None:
    sheets = [
        {
            "name": "Parties",
            "rows": [
                ["Name", "Role"],
                ["{{PERSON_1}}", "Director"],
                ["{{PERSON_2}}", "Witness"],
            ],
        },
        {
            "name": "Dates",
            "rows": [["Event", "When"], ["Signing", "2026-05-01"]],
        },
    ]
    blob = doc_authoring.sheets_to_xlsx_bytes(sheets)
    wb = load_workbook(io.BytesIO(blob))
    assert wb.sheetnames == ["Parties", "Dates"]
    ws = wb["Parties"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == ("Name", "Role")
    assert rows[1] == ("{{PERSON_1}}", "Director")


def test_sheets_to_xlsx_preserves_financial_types_formulas_and_charts() -> None:
    sheets = [
        {
            "name": "Financials",
            "rows": [
                ["Workstream", "Amount"],
                ["Base salary", "425000"],
                ["Super", "$46,750"],
                ["Sign-on", "12.5%"],
                ["Total cash", "=SUM(B2:B3)"],
            ],
            "charts": [
                {
                    "type": "bar",
                    "title": "Compensation exposure",
                    "dataRange": "B1:B3",
                    "categoriesRange": "A2:A3",
                    "anchor": "D2",
                    "titlesFromData": True,
                },
            ],
        },
    ]

    blob = doc_authoring.sheets_to_xlsx_bytes(sheets)
    wb = load_workbook(io.BytesIO(blob), data_only=False)
    ws = wb["Financials"]

    assert ws["B2"].value == 425000
    assert ws["B3"].value == 46750
    assert ws["B3"].number_format == "$#,##0.00"
    assert ws["B4"].value == 0.125
    assert ws["B4"].number_format == "0.00%"
    assert ws["B5"].value == "=SUM(B2:B3)"
    assert len(ws._charts) == 1


def test_sheets_to_xlsx_rejects_invalid_chart_range() -> None:
    with pytest.raises(doc_authoring.AuthoringError):
        doc_authoring.sheets_to_xlsx_bytes(
            [
                {
                    "name": "Bad",
                    "rows": [["Label", "Value"], ["A", "1"]],
                    "charts": [
                        {
                            "type": "bar",
                            "title": "Bad range",
                            "dataRange": "not-a-range",
                        },
                    ],
                },
            ]
        )


def test_blocks_rejects_unknown_type() -> None:
    with pytest.raises(doc_authoring.AuthoringError):
        doc_authoring.blocks_to_docx_bytes([{"type": "footnote", "content": "x"}])


def test_sheets_rejects_empty() -> None:
    with pytest.raises(doc_authoring.AuthoringError):
        doc_authoring.sheets_to_xlsx_bytes([])


# ----- agent_tools dispatcher ------------------------------------------------


def test_run_tool_writes_markdown_through_canvas_store(tmp_path, monkeypatch) -> None:
    # Sandbox canvas writes to tmp_path so the test doesn't pollute the
    # real OS temp dir.
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    result = agent_tools.run_tool(
        name="write_markdown_canvas",
        arguments={"filename": "brief.md", "content": "# Hello"},
        document_id="doc_test_md",
        forbidden_values=[],
    )
    assert result.filename == "brief.md"
    assert result.mime_type == "text/markdown"
    assert result.size > 0
    written = canvas_store.read("doc_test_md", "brief.md")
    assert written == b"# Hello"


def test_run_tool_writes_xlsx(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    result = agent_tools.run_tool(
        name="write_xlsx_canvas",
        arguments={
            "filename": "people.xlsx",
            "sheets": [{"name": "Parties", "rows": [["Name"], ["{{PERSON_1}}"]]}],
        },
        document_id="doc_test_xlsx",
        forbidden_values=["secretvalue"],
    )
    assert result.filename == "people.xlsx"
    assert "spreadsheetml" in result.mime_type
    blob = canvas_store.read("doc_test_xlsx", "people.xlsx")
    wb = load_workbook(io.BytesIO(blob))
    assert wb["Parties"]["A2"].value == "{{PERSON_1}}"


def test_run_tool_writes_financial_xlsx_with_formula_and_chart(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    result = agent_tools.run_tool(
        name="write_xlsx_canvas",
        arguments={
            "filename": "financials.xlsx",
            "sheets": [
                {
                    "name": "Analysis",
                    "rows": [
                        ["Category", "Amount"],
                        ["Revenue", "4250000"],
                        ["Costs", "980000"],
                        ["Margin", "=B2-B3"],
                    ],
                    "charts": [
                        {
                            "type": "bar",
                            "title": "Revenue and costs",
                            "dataRange": "B1:B3",
                            "categoriesRange": "A2:A3",
                        },
                    ],
                },
            ],
        },
        document_id="doc_test_financial_xlsx",
        forbidden_values=["Daniel Fleuren"],
    )

    assert result.filename == "financials.xlsx"
    blob = canvas_store.read("doc_test_financial_xlsx", "financials.xlsx")
    wb = load_workbook(io.BytesIO(blob), data_only=False)
    ws = wb["Analysis"]
    assert ws["B2"].value == 4250000
    assert ws["B3"].value == 980000
    assert ws["B4"].value == "=B2-B3"
    assert len(ws._charts) == 1


def test_run_tool_blocks_forbidden_value_in_markdown(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    raw_email = "daniel.fleuren@verridian.ai"
    with pytest.raises(TrustBoundaryViolation):
        agent_tools.run_tool(
            name="write_markdown_canvas",
            arguments={"filename": "leak.md", "content": f"Contact: {raw_email}"},
            document_id="doc_test_leak_md",
            forbidden_values=[raw_email],
        )


def test_run_tool_blocks_forbidden_value_in_xlsx_cell(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    raw_name = "Daniel Fleuren"
    with pytest.raises(TrustBoundaryViolation):
        agent_tools.run_tool(
            name="write_xlsx_canvas",
            arguments={
                "filename": "leak.xlsx",
                "sheets": [{"name": "X", "rows": [["Name"], [raw_name]]}],
            },
            document_id="doc_test_leak_xlsx",
            forbidden_values=[raw_name],
        )


def test_run_tool_blocks_forbidden_value_in_xlsx_chart_title(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    raw_name = "Daniel Fleuren"
    with pytest.raises(TrustBoundaryViolation):
        agent_tools.run_tool(
            name="write_xlsx_canvas",
            arguments={
                "filename": "leak.xlsx",
                "sheets": [
                    {
                        "name": "X",
                        "rows": [["Label", "Value"], ["A", "1"]],
                        "charts": [
                            {
                                "type": "bar",
                                "title": f"{raw_name} revenue",
                                "dataRange": "B1:B2",
                                "categoriesRange": "A2:A2",
                            },
                        ],
                    },
                ],
            },
            document_id="doc_test_leak_xlsx_chart",
            forbidden_values=[raw_name],
        )


def test_run_tool_blocks_forbidden_value_in_docx_table(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    raw_phone = "+61 412 345 678"
    with pytest.raises(TrustBoundaryViolation):
        agent_tools.run_tool(
            name="write_docx_canvas",
            arguments={
                "filename": "leak.docx",
                "blocks": [
                    {"type": "table", "rows": [["Phone"], [raw_phone]]},
                ],
            },
            document_id="doc_test_leak_docx",
            forbidden_values=[raw_phone],
        )


def test_run_tool_unknown_name_raises() -> None:
    with pytest.raises(agent_tools.ToolExecutionError):
        agent_tools.run_tool(
            name="write_html_canvas",
            arguments={},
            document_id="x",
            forbidden_values=[],
        )


def test_parse_arguments_handles_string_and_dict() -> None:
    assert agent_tools.parse_arguments('{"a": 1}') == {"a": 1}
    assert agent_tools.parse_arguments({"a": 1}) == {"a": 1}
    assert agent_tools.parse_arguments(None) == {}
    assert agent_tools.parse_arguments("") == {}
    with pytest.raises(agent_tools.ToolExecutionError):
        agent_tools.parse_arguments("not json")


def test_check_filename_appends_extension(tmp_path, monkeypatch) -> None:
    from app.services import canvas_store

    monkeypatch.setattr(canvas_store, "_ROOT", tmp_path)

    # filename without .md should get one appended
    result = agent_tools.run_tool(
        name="write_markdown_canvas",
        arguments={"filename": "summary", "content": "# Hi"},
        document_id="doc_test_ext",
        forbidden_values=[],
    )
    assert result.filename == "summary.md"


def test_tools_schema_shape_for_openai_compat() -> None:
    # Sanity: the schemas must be the OpenAI tool format that NVIDIA NIM,
    # OpenRouter, and the pi proxy all accept.
    assert len(agent_tools.TOOLS) == 16
    for tool in agent_tools.TOOLS:
        assert tool["type"] == "function"
        assert "name" in tool["function"]
        assert "parameters" in tool["function"]
        params = tool["function"]["parameters"]
        assert params["type"] == "object"
        assert "properties" in params
