"""Save protected preview edits into the synthesized workspace."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services import preview_editor
from app.services.llm_client import TrustBoundaryViolation

router = APIRouter()

Variant = Literal["synthesized"]


class XlsxEditRequest(BaseModel):
    variant: Variant
    sheets: list[dict[str, Any]]
    filename: str | None = None


class DocxEditRequest(BaseModel):
    variant: Variant
    text: str
    filename: str | None = None


class PdfEditRequest(BaseModel):
    variant: Variant
    note: str = ""
    kind: str = "comment"
    tone: str = "acrobat"
    filename: str | None = None


class PreviewEditResponse(BaseModel):
    ok: bool
    filename: str
    mimeType: str
    size: int
    summary: str


@router.post("/preview-edit/{documentId}/xlsx", response_model=PreviewEditResponse)
async def save_xlsx(documentId: str, body: XlsxEditRequest) -> PreviewEditResponse:
    return _response(
        documentId,
        lambda: preview_editor.save_xlsx_edit(
            documentId,
            sheets=body.sheets,
            filename=body.filename or "cloak_preview_edited_workbook.xlsx",
        ),
    )


@router.post("/preview-edit/{documentId}/docx", response_model=PreviewEditResponse)
async def save_docx(documentId: str, body: DocxEditRequest) -> PreviewEditResponse:
    return _response(
        documentId,
        lambda: preview_editor.save_docx_edit(
            documentId,
            text=body.text,
            filename=body.filename or "cloak_preview_edited_document.docx",
        ),
    )


@router.post("/preview-edit/{documentId}/pdf", response_model=PreviewEditResponse)
async def save_pdf(documentId: str, body: PdfEditRequest) -> PreviewEditResponse:
    return _response(
        documentId,
        lambda: preview_editor.save_pdf_edit(
            documentId,
            note=body.note,
            kind=body.kind,
            tone=body.tone,
            filename=body.filename or "cloak_preview_edited_pdf.pdf",
        ),
    )


def _response(document_id: str, write_fn) -> PreviewEditResponse:
    try:
        artifact = write_fn()
    except TrustBoundaryViolation as exc:
        raise error("TRUST_BOUNDARY_VIOLATION", str(exc), 400) from exc
    except preview_editor.PreviewEditError as exc:
        message = str(exc)
        if message.startswith("No session"):
            raise error("DOCUMENT_NOT_FOUND", message, 404) from exc
        raise error("VALIDATION_ERROR", message, 400) from exc
    except ValueError as exc:
        raise error("VALIDATION_ERROR", str(exc), 400) from exc
    return PreviewEditResponse(
        ok=True,
        filename=artifact.filename,
        mimeType=artifact.mime_type,
        size=artifact.size,
        summary=f"Updated Synthesized preview from protected edit: {artifact.filename}",
    )
