"""Agent tool-use surface for the chat endpoint.

OpenAI-format tools the model can call to drop deliverables into
the per-session canvas:

  * ``write_markdown_canvas`` — prose briefs, summaries
  * ``write_docx_canvas``     — structured Word docs (heading/para/list/table)
  * ``write_xlsx_canvas``     — structured Excel sheets
  * ``set_xlsx_cell_canvas`` / ``append_xlsx_row_canvas`` /
    ``apply_xlsx_analysis_pack_canvas`` / ``append_docx_section_canvas`` /
    ``append_docx_review_pack_canvas`` / ``annotate_pdf_preview_canvas`` /
    ``stamp_pdf_preview_canvas`` —
    mutate the synthesized preview workspace directly
  * ``build_excel_model_canvas`` / ``write_report_email_canvas`` /
    ``build_word_pack_canvas`` / ``build_pdf_export_canvas`` —
    deterministic local Document Studio actions from the synthetic view

Every tool execution re-validates its rendered text against the
session's forbidden-values list (defense in depth — the model only sees
synthesised context, but verify on the way out).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from app.services import canvas_store, doc_authoring, document_studio, pdf_editor, preview_editor
from app.services import llm_client as llm

logger = logging.getLogger(__name__)


_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")


# OpenAI tools schema. NVIDIA Nemotron, OpenRouter and pi-openai-proxy
# all accept this exact shape via ``chat.completions.create(tools=...)``.
TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "write_markdown_canvas",
            "description": (
                "Write a markdown deliverable (brief, summary, memo) into "
                "the per-session canvas. Use for prose, headings, bullet "
                "lists. The user sees the rendered file in the Canvas tab."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": "File name, must end in .md and contain only [A-Za-z0-9._-]",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full markdown content.",
                    },
                },
                "required": ["filename", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_docx_canvas",
            "description": (
                "Author a Microsoft Word .docx into the per-session canvas. "
                "Use for formal letters, structured briefs, anything that "
                "benefits from real Word styling and tables."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string"},
                    "blocks": {
                        "type": "array",
                        "description": (
                            "Ordered document blocks. Each block has 'type' "
                            "and the matching payload."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {
                                    "type": "string",
                                    "enum": ["heading", "paragraph", "list", "table"],
                                },
                                "content": {"type": "string"},
                                "level": {"type": "integer", "minimum": 1, "maximum": 3},
                                "items": {"type": "array", "items": {"type": "string"}},
                                "ordered": {"type": "boolean"},
                                "rows": {
                                    "type": "array",
                                    "items": {"type": "array", "items": {"type": "string"}},
                                },
                            },
                            "required": ["type"],
                        },
                    },
                },
                "required": ["filename", "blocks"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "burn_in_redactions",
            "description": (
                "Produce a permanently redacted copy of a PDF from the "
                "session's ledger of detected/marked PII. The original "
                "session PDF is untouched; the new file lands in Canvas. "
                "Pick a distinct filename for chained calls — duplicate "
                "filenames overwrite."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": (
                            "Output .pdf name in Canvas (will get .pdf appended if missing)."
                        ),
                    },
                    "source": {
                        "type": "string",
                        "description": "'original' or a prior .pdf artifact in Canvas.",
                        "default": "original",
                    },
                    "scope": {
                        "type": "string",
                        "enum": ["all", "detected_only", "marked_only"],
                        "default": "all",
                    },
                },
                "required": ["filename"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reorder_pages",
            "description": (
                "Produce a copy of a PDF with pages deleted, reordered, "
                "and/or rotated. Applied in this fixed order: deletions "
                "first, then page_order over the survivors, then rotations "
                "on final positions. Writes to Canvas — pick a distinct "
                "filename for chained calls."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string"},
                    "source": {"type": "string", "default": "original"},
                    "deletions": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                        "description": "1-indexed pages to drop. Applied first.",
                    },
                    "page_order": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                        "description": (
                            "1-indexed permutation over post-deletion pages. "
                            "Must list every surviving page exactly once."
                        ),
                    },
                    "rotations": {
                        "type": "object",
                        "description": ("Map of 1-indexed final-position page -> 90, 180, or 270."),
                    },
                },
                "required": ["filename"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_xlsx_canvas",
            "description": (
                "Author a Microsoft Excel .xlsx into the per-session canvas. "
                "Use whenever the user asks for financial analysis, formulas, "
                "charts, schedules, registers, or anything tabular. Cells may "
                "be strings; numeric-looking strings become numeric Excel "
                "cells, and formulas must begin with '='."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string"},
                    "sheets": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "rows": {
                                    "type": "array",
                                    "items": {
                                        "type": "array",
                                        # NVIDIA's tool-call validator only
                                        # accepts ``[type, "null"]`` two-form
                                        # nullables — a four-way union here
                                        # used to fail with 422
                                        # ``unsupported_parameter``. Cells
                                        # arrive as strings; ``_coerce_cell``
                                        # in doc_authoring still accepts
                                        # int/float/bool at runtime.
                                        "items": {
                                            "type": ["string", "null"],
                                        },
                                    },
                                },
                                "charts": {
                                    "type": "array",
                                    "description": (
                                        "Optional Excel charts on this sheet. "
                                        "Use dataRange and categoriesRange in "
                                        "A1 notation, e.g. dataRange='B1:B5', "
                                        "categoriesRange='A2:A5'."
                                    ),
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "type": {
                                                "type": "string",
                                                "enum": ["bar", "line", "pie"],
                                            },
                                            "title": {"type": "string"},
                                            "dataRange": {"type": "string"},
                                            "categoriesRange": {"type": "string"},
                                            "anchor": {"type": "string"},
                                            "titlesFromData": {"type": "boolean"},
                                        },
                                        "required": ["type", "title", "dataRange"],
                                    },
                                },
                            },
                            "required": ["name", "rows"],
                        },
                    },
                },
                "required": ["filename", "sheets"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_xlsx_cell_canvas",
            "description": (
                "Edit the live Synthesized Excel preview by setting one cell. "
                "Use for targeted workbook edits, formulas, assumptions, and "
                "agent-created calculations. The original workbook is untouched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sheet_name": {"type": "string"},
                    "cell": {
                        "type": "string",
                        "description": "A1-style cell coordinate, e.g. B12.",
                    },
                    "value": {
                        "type": ["string", "null"],
                        "description": "Cell value or formula. Formulas must start with '='.",
                    },
                    "filename": {"type": "string"},
                },
                "required": ["sheet_name", "cell", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_xlsx_row_canvas",
            "description": (
                "Append a row to a sheet in the live Synthesized Excel preview. "
                "Use for adding analysis rows, assumptions, outputs, or agent "
                "notes while staying inside the protected workspace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sheet_name": {"type": "string"},
                    "values": {
                        "type": "array",
                        "items": {"type": ["string", "null"]},
                    },
                    "filename": {"type": "string"},
                },
                "required": ["sheet_name", "values"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_xlsx_analysis_pack_canvas",
            "description": (
                "Add an Excel-style analysis sheet to the live Synthesized "
                "workbook, including formulas, autofilter, freeze panes, "
                "conditional formatting, and a chart. Use when the user asks "
                "for spreadsheet analysis, visualisations, pivots, or model "
                "controls. The original workbook is untouched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sheet_name": {
                        "type": "string",
                        "description": (
                            "Optional source sheet to analyze. Defaults to active sheet."
                        ),
                    },
                    "filename": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_docx_section_canvas",
            "description": (
                "Append a structured section to the live Synthesized Word "
                "preview. Use for reports, findings, task lists, review notes, "
                "and agent-written document edits. The original DOCX is untouched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string"},
                    "paragraphs": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "bullets": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "filename": {"type": "string"},
                },
                "required": ["heading"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_docx_review_pack_canvas",
            "description": (
                "Append a Word-style review pack to the live Synthesized DOCX "
                "preview, including header/footer text, comments section, "
                "tracked-decision notes, checklist bullets, and an action table. "
                "The original DOCX is untouched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "filename": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "annotate_pdf_preview_canvas",
            "description": (
                "Add a protected annotation note to the live Synthesized PDF "
                "preview. Use for review stamps, comments, summaries, and "
                "agent annotations. The original PDF is untouched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string"},
                    "filename": {"type": "string"},
                },
                "required": ["note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stamp_pdf_preview_canvas",
            "description": (
                "Apply an Acrobat-style protected note to the live Synthesized "
                "PDF preview. Kinds include comment, stamp, redaction, organize, "
                "and fill_sign. The original PDF is untouched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["comment", "stamp", "redaction", "organize", "fill_sign"],
                    },
                    "note": {"type": "string"},
                    "filename": {"type": "string"},
                },
                "required": ["kind", "note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_excel_model_canvas",
            "description": (
                "Create a local Excel workbench in Canvas from the synthesized "
                "document view: formulas, charts, entity policy ledger, and "
                "source snapshot. Use this when the user asks you to work with "
                "spreadsheet data, run formulas, or create visualisations."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_report_email_canvas",
            "description": (
                "Write a markdown report plus stakeholder email draft into "
                "Canvas using the synthesized data points only."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_word_pack_canvas",
            "description": (
                "Create a structured Word .docx work pack in Canvas from the "
                "synthesized document view."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_pdf_export_canvas",
            "description": (
                "Create a board-ready PDF summary in Canvas from the "
                "synthesized document view."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
]


@dataclass(frozen=True)
class ToolResult:
    tool_name: str
    filename: str
    mime_type: str
    size: int
    summary: str  # short message that becomes the role:tool reply


class ToolExecutionError(RuntimeError):
    """Raised when a tool call fails — message becomes the role:tool reply."""


def run_tool(  # noqa: PLR0911, PLR0912
    *,
    name: str,
    arguments: dict[str, Any],
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> ToolResult:
    """Dispatch a tool call from the model. Writes through canvas_store
    AFTER the trust-boundary gate accepts the rendered text."""
    if name == "write_markdown_canvas":
        return _do_markdown(arguments, document_id, forbidden_values)
    if name == "write_docx_canvas":
        return _do_docx(arguments, document_id, forbidden_values)
    if name == "write_xlsx_canvas":
        return _do_xlsx(arguments, document_id, forbidden_values)
    if name == "set_xlsx_cell_canvas":
        return _do_set_xlsx_cell(arguments, document_id)
    if name == "append_xlsx_row_canvas":
        return _do_append_xlsx_row(arguments, document_id)
    if name == "apply_xlsx_analysis_pack_canvas":
        return _do_apply_xlsx_analysis(arguments, document_id)
    if name == "append_docx_section_canvas":
        return _do_append_docx_section(arguments, document_id)
    if name == "append_docx_review_pack_canvas":
        return _do_append_docx_review_pack(arguments, document_id)
    if name == "annotate_pdf_preview_canvas":
        return _do_annotate_pdf(arguments, document_id)
    if name == "stamp_pdf_preview_canvas":
        return _do_stamp_pdf(arguments, document_id)
    if name == "burn_in_redactions":
        return _do_burn_in(arguments, document_id, forbidden_values)
    if name == "reorder_pages":
        return _do_reorder(arguments, document_id, forbidden_values)
    if name == "build_excel_model_canvas":
        return _do_studio("excel-model", name, document_id)
    if name == "write_report_email_canvas":
        return _do_studio("data-email", name, document_id)
    if name == "build_word_pack_canvas":
        return _do_studio("word-pack", name, document_id)
    if name == "build_pdf_export_canvas":
        return _do_studio("pdf-export", name, document_id)
    raise ToolExecutionError(f"unknown tool: {name}")


def parse_arguments(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    """The OpenAI streaming protocol concatenates tool-call args as a
    JSON-encoded string. Some providers send the dict already parsed."""
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ToolExecutionError(f"tool arguments not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ToolExecutionError("tool arguments must decode to an object")
    return parsed


def _check_filename(filename: str, *, must_end: str) -> str:
    if not isinstance(filename, str) or not filename:
        raise ToolExecutionError("filename is required")
    if not filename.endswith(must_end):
        # Auto-append the right extension so the model can be sloppy.
        filename = f"{filename.rstrip('.')}{must_end}"
    if not _FILENAME_RE.match(filename):
        raise ToolExecutionError(f"invalid filename {filename!r} — only [A-Za-z0-9._-], ≤120 chars")
    return filename


def _gate(
    text: str,
    *,
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> None:
    """Trust-boundary check on the about-to-be-written text. Re-uses the
    same _enforce_trust_boundary callers see on outbound prompts so the
    behaviour and audit trail stays consistent."""
    if forbidden_values is None:
        return
    llm._enforce_trust_boundary(
        text,
        forbidden_values=forbidden_values,
        session_id=document_id,
    )


def _do_markdown(
    args: dict[str, Any],
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> ToolResult:
    filename = _check_filename(str(args.get("filename") or "brief.md"), must_end=".md")
    content = args.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ToolExecutionError("markdown 'content' is required and must be non-empty")
    _gate(
        doc_authoring.all_text_for_boundary_check(markdown=content),
        document_id=document_id,
        forbidden_values=forbidden_values,
    )
    blob = doc_authoring.markdown_to_bytes(content)
    artifact = canvas_store.write(document_id, filename, blob)
    return ToolResult(
        tool_name="write_markdown_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Wrote {artifact.filename} ({artifact.size} bytes) to canvas.",
    )


def _do_docx(
    args: dict[str, Any],
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> ToolResult:
    filename = _check_filename(str(args.get("filename") or "brief.docx"), must_end=".docx")
    blocks = args.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ToolExecutionError("docx 'blocks' is required and must be a non-empty array")
    _gate(
        doc_authoring.all_text_for_boundary_check(blocks=blocks),
        document_id=document_id,
        forbidden_values=forbidden_values,
    )
    try:
        blob = doc_authoring.blocks_to_docx_bytes(blocks)
    except doc_authoring.AuthoringError as exc:
        raise ToolExecutionError(str(exc)) from exc
    artifact = canvas_store.write(document_id, filename, blob)
    return ToolResult(
        tool_name="write_docx_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Wrote {artifact.filename} ({artifact.size} bytes) to canvas.",
    )


def _do_burn_in(
    args: dict[str, Any],
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> ToolResult:
    filename = _check_filename(
        str(args.get("filename") or "redacted.pdf"),
        must_end=".pdf",
    )
    source = str(args.get("source") or "original")
    scope = str(args.get("scope") or "all")
    if scope not in {"all", "detected_only", "marked_only"}:
        raise ToolExecutionError(
            f"invalid scope {scope!r} — must be 'all', 'detected_only', or 'marked_only'"
        )

    try:
        artifact = pdf_editor.burn_in(
            document_id=document_id,
            filename=filename,
            source=source,
            scope=scope,  # type: ignore[arg-type]
            forbidden_values=forbidden_values,
        )
    except pdf_editor.ToolExecutionError as exc:
        raise ToolExecutionError(str(exc)) from exc

    return ToolResult(
        tool_name="burn_in_redactions",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Wrote {artifact.filename} ({artifact.size} bytes) — redactions burnt in.",
    )


def _do_reorder(
    args: dict[str, Any],
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> ToolResult:
    filename = _check_filename(
        str(args.get("filename") or "reordered.pdf"),
        must_end=".pdf",
    )
    source = str(args.get("source") or "original")
    deletions = args.get("deletions")
    page_order = args.get("page_order")
    raw_rotations = args.get("rotations")

    rotations: dict[int, int] | None = None
    if raw_rotations is not None:
        if not isinstance(raw_rotations, dict):
            raise ToolExecutionError("rotations must be an object")
        rotations = {}
        for k, v in raw_rotations.items():
            try:
                rotations[int(k)] = int(v)
            except (TypeError, ValueError) as exc:
                raise ToolExecutionError(
                    f"rotations keys and values must be integers (got {k!r}: {v!r})"
                ) from exc

    try:
        artifact = pdf_editor.reorder(
            document_id=document_id,
            filename=filename,
            source=source,
            deletions=list(deletions) if deletions else None,
            page_order=list(page_order) if page_order else None,
            rotations=rotations,
        )
    except pdf_editor.ToolExecutionError as exc:
        raise ToolExecutionError(str(exc)) from exc

    return ToolResult(
        tool_name="reorder_pages",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Wrote {artifact.filename} ({artifact.size} bytes) — pages edited.",
    )


def _do_xlsx(
    args: dict[str, Any],
    document_id: str,
    forbidden_values: Collection[str] | None,
) -> ToolResult:
    filename = _check_filename(str(args.get("filename") or "data.xlsx"), must_end=".xlsx")
    sheets = args.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        raise ToolExecutionError("xlsx 'sheets' is required and must be a non-empty array")
    _gate(
        doc_authoring.all_text_for_boundary_check(sheets=sheets),
        document_id=document_id,
        forbidden_values=forbidden_values,
    )
    try:
        blob = doc_authoring.sheets_to_xlsx_bytes(sheets)
    except doc_authoring.AuthoringError as exc:
        raise ToolExecutionError(str(exc)) from exc
    artifact = canvas_store.write(document_id, filename, blob)
    return ToolResult(
        tool_name="write_xlsx_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Wrote {artifact.filename} ({artifact.size} bytes) to canvas.",
    )


def _do_set_xlsx_cell(args: dict[str, Any], document_id: str) -> ToolResult:
    try:
        artifact = preview_editor.set_xlsx_cell(
            document_id,
            sheet_name=str(args.get("sheet_name") or ""),
            cell=str(args.get("cell") or ""),
            value=args.get("value"),
            filename=str(args.get("filename") or "cloak_agent_edited_workbook.xlsx"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="set_xlsx_cell_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Updated Synthesized Excel preview cell in {artifact.filename}.",
    )


def _do_append_xlsx_row(args: dict[str, Any], document_id: str) -> ToolResult:
    values = args.get("values")
    if not isinstance(values, list):
        raise ToolExecutionError("values must be an array")
    try:
        artifact = preview_editor.append_xlsx_row(
            document_id,
            sheet_name=str(args.get("sheet_name") or ""),
            values=values,
            filename=str(args.get("filename") or "cloak_agent_edited_workbook.xlsx"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="append_xlsx_row_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Appended row to Synthesized Excel preview in {artifact.filename}.",
    )


def _do_apply_xlsx_analysis(args: dict[str, Any], document_id: str) -> ToolResult:
    try:
        artifact = preview_editor.apply_xlsx_analysis_pack(
            document_id,
            sheet_name=str(args.get("sheet_name") or "") or None,
            filename=str(args.get("filename") or "cloak_agent_analysis_workbook.xlsx"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="apply_xlsx_analysis_pack_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=(
            "Added formulas, chart, filters, and formatting to Synthesized "
            f"Excel preview in {artifact.filename}."
        ),
    )


def _do_append_docx_section(args: dict[str, Any], document_id: str) -> ToolResult:
    paragraphs = args.get("paragraphs")
    bullets = args.get("bullets")
    try:
        artifact = preview_editor.append_docx_section(
            document_id,
            heading=str(args.get("heading") or ""),
            paragraphs=paragraphs if isinstance(paragraphs, list) else None,
            bullets=bullets if isinstance(bullets, list) else None,
            filename=str(args.get("filename") or "cloak_agent_edited_document.docx"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="append_docx_section_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Appended section to Synthesized Word preview in {artifact.filename}.",
    )


def _do_append_docx_review_pack(args: dict[str, Any], document_id: str) -> ToolResult:
    try:
        artifact = preview_editor.append_docx_review_pack(
            document_id,
            title=str(args.get("title") or "Agent Review Pack"),
            filename=str(args.get("filename") or "cloak_agent_review_document.docx"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="append_docx_review_pack_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Appended Word review pack to Synthesized preview in {artifact.filename}.",
    )


def _do_annotate_pdf(args: dict[str, Any], document_id: str) -> ToolResult:
    try:
        artifact = preview_editor.save_pdf_edit(
            document_id,
            note=str(args.get("note") or ""),
            kind="comment",
            filename=str(args.get("filename") or "cloak_agent_edited_pdf.pdf"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="annotate_pdf_preview_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Annotated Synthesized PDF preview in {artifact.filename}.",
    )


def _do_stamp_pdf(args: dict[str, Any], document_id: str) -> ToolResult:
    try:
        artifact = preview_editor.save_pdf_edit(
            document_id,
            note=str(args.get("note") or ""),
            kind=str(args.get("kind") or "comment"),
            filename=str(args.get("filename") or "cloak_agent_stamped_pdf.pdf"),
        )
    except preview_editor.PreviewEditError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name="stamp_pdf_preview_canvas",
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=f"Stamped Synthesized PDF preview in {artifact.filename}.",
    )


def _do_studio(
    action: document_studio.StudioAction,
    tool_name: str,
    document_id: str,
) -> ToolResult:
    try:
        artifact = document_studio.run_action(document_id, action)
    except document_studio.StudioError as exc:
        raise ToolExecutionError(str(exc)) from exc
    return ToolResult(
        tool_name=tool_name,
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        size=artifact.size,
        summary=(
            f"Wrote {artifact.filename} ({artifact.size} bytes) to canvas "
            "from synthesized data."
        ),
    )
